"""
Rule to detect instanceList widgets that set selectedValues over an empty values list.

A selected id is only displayed when the same instance is also present in values. With
an empty values list the saved selection is there, but the prompt looks empty.

This rule checks PMD and POD instanceList widgets.
"""
import re
from typing import Any, Dict, Generator

from ...base import Finding, FixStrategy, Category
from ....models import PMDModel, PodModel, ProjectContext
from ..shared import StructureRuleBase
from ..shared.script_references import iter_pmd_widgets

_EMPTY_LIST_SCRIPT = re.compile(r"\s*<%\s*\[\s*\]\s*;?\s*%>\s*")


class InstanceListSelectedValuesWithoutValuesRule(StructureRuleBase):
    """Flags instanceList widgets with selectedValues and an explicitly empty values list."""

    ID = "InstanceListSelectedValuesWithoutValuesRule"
    DESCRIPTION = "Detects instanceList widgets that set selectedValues with an empty values list, so the saved selection is not shown"
    SEVERITY = "ACTION"
    CATEGORY = Category.WIDGET
    FIX_STRATEGY = FixStrategy.HUMAN_REVIEW
    AVAILABLE_SETTINGS = {}  # This rule does not support custom configuration

    DOCUMENTATION = {
        'why': '''An `instanceList` shows a selected instance only when it can find that instance in its `values`. `selectedValues` carries ids alone, so with `values` set to an empty list there is nothing to match and the prompt is drawn empty, although a value was saved. This usually appears on edit pages that reload a stored selection. The build passes and no error is raised; the user just sees a blank prompt and may overwrite the saved value.''',
        'catches': [
            'An `instanceList` with `selectedValues` and `"values": []`',
            'An `instanceList` with `selectedValues` and `"values": "<% [] %>"`',
            'Widgets that use `selectedValuesAndDescriptors` are not flagged'
        ],
        'examples': '''**Example violation:**

```json
{
  "type": "instanceList",
  "id": "savedWorker",
  "label": "Worker",
  "values": [],  // ❌ Nothing to match the selection against
  "selectedValues": "<% [getRecord.worker.id] %>"
}
```

**Fix:**

```json
{
  "type": "instanceList",
  "id": "savedWorker",
  "label": "Worker",
  "selectedValuesAndDescriptors": "<% [{'id': getRecord.worker.id, 'descriptor': getRecord.worker.descriptor}] %>"  // ✅ Carries its own descriptor
}
```''',
        'recommendation': 'Use `selectedValuesAndDescriptors` with both `id` and `descriptor`, or make sure `values` contains the selected instances before `selectedValues` is applied.'
    }

    def get_description(self) -> str:
        """Get rule description."""
        return self.DESCRIPTION

    def visit_pmd(self, pmd_model: PMDModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check every instanceList of a PMD page."""
        for widget, path in iter_pmd_widgets(self, pmd_model):
            yield from self._check_widget(widget, pmd_model, path)

    def visit_pod(self, pod_model: PodModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check every instanceList of a POD template."""
        for path, widget in self.find_pod_widgets(pod_model):
            if isinstance(widget, dict):
                yield from self._check_widget(widget, pod_model, path)

    def _check_widget(self, widget: Dict[str, Any], model, widget_path: str) -> Generator[Finding, None, None]:
        """Yield a finding when the widget selects values but offers an empty list."""
        if widget.get('type') != 'instanceList':
            return
        if 'selectedValues' not in widget or 'selectedValuesAndDescriptors' in widget:
            return

        values = widget.get('values')
        is_empty = values == [] or (isinstance(values, str) and _EMPTY_LIST_SCRIPT.fullmatch(values) is not None)
        if not is_empty:
            return

        widget_id = widget.get('id', 'unknown_instanceList')
        line_number = 1
        if getattr(model, 'source_content', None) and widget.get('id'):
            line_number = self.get_field_line_number(model, 'id', widget_id)

        yield self._create_finding(
            message=f"instanceList '{widget_id}' sets selectedValues but its values list is empty. A selected id is only "
                    f"shown when it is also in values, so the saved selection will not appear. Use "
                    f"selectedValuesAndDescriptors with id and descriptor, or fill values first.",
            file_path=model.file_path,
            line=line_number,
            path=f"{widget_path}.selectedValues" if widget_path else None,
        )
