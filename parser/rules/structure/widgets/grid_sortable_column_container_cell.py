"""
Rule to detect sortable grid columns whose cell is a container widget.

A column only gets its sort and filter menu when the cellTemplate is the value widget
itself. With a section or fieldSet as the cellTemplate the menu is silently missing.

This rule checks PMD and POD grid widgets.
"""
from typing import Any, Dict, Generator

from ...base import Finding, FixStrategy, Category
from ....models import PMDModel, PodModel, ProjectContext
from ..shared import StructureRuleBase
from ..shared.script_references import iter_pmd_widgets

CONTAINER_CELL_TYPES = ("section", "fieldSet")


class GridSortableColumnContainerCellRule(StructureRuleBase):
    """Flags sortableAndFilterable columns whose cellTemplate is a section or fieldSet."""

    ID = "GridSortableColumnContainerCellRule"
    DESCRIPTION = "Detects sortableAndFilterable grid columns whose cellTemplate is a section or fieldSet, which get no sort or filter menu"
    SEVERITY = "ACTION"
    CATEGORY = Category.WIDGET
    FIX_STRATEGY = FixStrategy.HUMAN_REVIEW
    AVAILABLE_SETTINGS = {}  # This rule does not support custom configuration

    DOCUMENTATION = {
        'why': '''A grid column marked `sortableAndFilterable` gets its sort and filter menu only when the `cellTemplate` is the value widget itself (a `text`, `number`, `date` and so on). When the cell is wrapped in a `section` or `fieldSet`, usually to carry a hidden field next to the visible one, the column header shows no menu at all. Nothing warns about it: the build passes, the page opens, and the column simply cannot be sorted or filtered. The other columns of the grid are not affected.''',
        'catches': [
            'A column with `sortableAndFilterable: true` whose `cellTemplate` has type `section`',
            'A column with `sortableAndFilterable: true` whose `cellTemplate` has type `fieldSet`'
        ],
        'examples': '''**Example violation:**

```json
{
  "type": "column",
  "columnId": "workerColumn",
  "label": "Worker",
  "sortableAndFilterable": true,
  "cellTemplate": {
    "type": "section",  // ❌ A container as the cell: no sort or filter menu
    "children": [
      { "type": "text", "id": "workerName", "value": "<% row.worker.descriptor %>" },
      { "type": "text", "id": "workerId", "visible": false, "value": "<% row.worker.id %>" }
    ]
  }
}
```

**Fix:**

```json
{
  "type": "column",
  "columnId": "workerColumn",
  "label": "Worker",
  "sortableAndFilterable": true,
  "cellTemplate": { "type": "text", "id": "workerName", "value": "<% row.worker.descriptor %>" }  // ✅ The value widget is the cell
},
{
  "type": "column",
  "columnId": "workerIdColumn",
  "cellTemplate": { "type": "text", "id": "workerId", "visible": false, "value": "<% row.worker.id %>" }  // ✅ Hidden field in its own column
}
```''',
        'recommendation': 'Make the visible value widget the `cellTemplate` itself, and move hidden or secondary fields into a separate column that is not sortable.'
    }

    def get_description(self) -> str:
        """Get rule description."""
        return self.DESCRIPTION

    def visit_pmd(self, pmd_model: PMDModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check every grid of a PMD page."""
        for widget, path in iter_pmd_widgets(self, pmd_model):
            if widget.get('type') == 'grid':
                yield from self._check_grid(widget, pmd_model, path)

    def visit_pod(self, pod_model: PodModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check every grid of a POD template."""
        for path, widget in self.find_pod_widgets(pod_model):
            if isinstance(widget, dict) and widget.get('type') == 'grid':
                yield from self._check_grid(widget, pod_model, path)

    def _check_grid(self, grid: Dict[str, Any], model, grid_path: str) -> Generator[Finding, None, None]:
        """Yield a finding for each sortable column of the grid whose cell is a container."""
        columns = grid.get('columns', [])
        if not isinstance(columns, list):
            return

        grid_id = grid.get('id', 'unknown_grid')
        for index, column in enumerate(columns):
            if not isinstance(column, dict):
                continue
            sortable = column.get('sortableAndFilterable')
            if not (sortable is True or (isinstance(sortable, str) and sortable.lower() == 'true')):
                continue
            cell = column.get('cellTemplate')
            if not isinstance(cell, dict) or cell.get('type') not in CONTAINER_CELL_TYPES:
                continue

            column_id = column.get('columnId', 'unknown_column')
            line_number = 1
            if getattr(model, 'source_content', None) and column.get('columnId'):
                line_number = self.get_field_line_number(model, 'columnId', column_id)

            yield self._create_finding(
                message=f"Column '{column_id}' of grid '{grid_id}' is sortableAndFilterable, but its cellTemplate is a "
                        f"{cell.get('type')}. The column gets no sort or filter menu and nothing warns about it. Make the "
                        f"visible widget the cellTemplate itself and move hidden fields to a separate column.",
                file_path=model.file_path,
                line=line_number,
                path=f"{grid_path}.columns.{index}.cellTemplate" if grid_path else None,
            )
