"""
Rule to detect a page onLoad script that reads or changes a widget.

Widgets are built after the page onLoad script has run. A widget id used there is an
unknown variable at that moment: the app builds, and the page then fails in the tenant.
"""
from typing import Generator

from ...base import Finding, FixStrategy, Category
from ....models import PMDModel, PodModel, ProjectContext
from ..shared import StructureRuleBase
from ..shared.script_references import (
    declared_names, parse_script_value, pmd_widget_ids, referenced_names,
)


class PMDOnLoadWidgetReferenceRule(StructureRuleBase):
    """Flags widget ids used inside the page-level onLoad script."""

    ID = "PMDOnLoadWidgetReferenceRule"
    DESCRIPTION = "Detects page onLoad scripts that reference widgets, which do not exist yet when onLoad runs"
    SEVERITY = "ACTION"
    CATEGORY = Category.STRUCTURE
    FIX_STRATEGY = FixStrategy.HUMAN_REVIEW
    AVAILABLE_SETTINGS = {}  # This rule does not support custom configuration

    DOCUMENTATION = {
        'why': '''The page-level `onLoad` script runs before the widgets of the page are built. A widget id used there (`total.setValue(...)`, `n1.value`) is not defined yet. The build does not catch it: the app deploys, and the page then fails to open. The page itself only shows a generic error; the real message, `Unknown Variable found: <widgetId>`, is in the debug log.''',
        'catches': [
            'A widget id read inside the page-level `onLoad` script',
            'A widget method or property set from `onLoad` (`setValue`, `setVisible`, `.visible = ...`)',
            'Widget ids interpolated into a template literal inside `onLoad`'
        ],
        'examples': '''**Example violation:**

```json
{
  "onLoad": "<% total.setValue(getAmounts.data[0].amount); %>",  // ❌ 'total' does not exist yet
  "presentation": {
    "body": {
      "type": "section",
      "children": [
        { "type": "text", "id": "total", "label": "Total" }
      ]
    }
  }
}
```

**Fix:**

```json
{
  "onLoad": "<% pageVariables.total = getAmounts.data[0].amount; %>",  // ✅ Keep the result in a page variable
  "presentation": {
    "body": {
      "type": "section",
      "children": [
        { "type": "text", "id": "total", "label": "Total", "value": "<% pageVariables.total %>" }  // ✅ The widget reads it
      ]
    }
  }
}
```''',
        'recommendation': 'Work the value out in `onLoad`, store it in `pageVariables`, and let the widget read it from its own `value`. To change a widget after the page is shown, do it from a widget event such as `onChange`.'
    }

    def get_description(self) -> str:
        """Get rule description."""
        return self.DESCRIPTION

    def visit_pmd(self, pmd_model: PMDModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check the page-level onLoad script for widget references."""
        ast = parse_script_value(pmd_model.onLoad)
        if ast is None:
            return

        widget_ids = pmd_widget_ids(self, pmd_model)
        if not widget_ids:
            return

        endpoint_names = {
            endpoint.get('name')
            for endpoint in (pmd_model.inboundEndpoints or []) + (pmd_model.outboundEndpoints or [])
            if isinstance(endpoint, dict)
        }
        touched = sorted((referenced_names(ast) & widget_ids) - declared_names(ast) - endpoint_names)
        if not touched:
            return

        quoted = ", ".join(f"'{name}'" for name in touched)
        noun = "widget" if len(touched) == 1 else "widgets"
        yield self._create_finding(
            message=f"Page onLoad references {noun} {quoted}. Widgets do not exist yet when onLoad runs, so the page fails "
                    f"in the tenant with \"Unknown Variable found: {touched[0]}\". Store the result in pageVariables and "
                    f"read it from the widget's own value instead.",
            file_path=pmd_model.file_path,
            line=self.find_pattern_line_number(pmd_model, '"onLoad"', case_sensitive=True),
            path="onLoad",
        )

    def visit_pod(self, pod_model: PodModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """PODs have no page-level onLoad."""
        yield from ()
