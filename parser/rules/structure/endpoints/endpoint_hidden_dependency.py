"""
Rule to detect an inbound endpoint whose url depends on another endpoint only through a page function.

The page works out the order of its inbound endpoint calls from the names each url
expression mentions. A dependency that is only visible inside a page-script function is
not seen, the url is built too early, and the page fails in the tenant.
"""
from typing import Generator

from ...base import Finding, FixStrategy, Category
from ....models import PMDModel, PodModel, ProjectContext
from ..shared import StructureRuleBase
from ..shared.script_references import (
    names_read_through, page_functions, parse_script_value, referenced_names,
)
from utils.jsonpath import endpoint_jsonpath


class EndpointHiddenDependencyRule(StructureRuleBase):
    """Flags inbound endpoint urls that read another endpoint only inside a page-script function."""

    ID = "EndpointHiddenDependencyRule"
    DESCRIPTION = "Detects inbound endpoint urls that depend on another endpoint only through a page script function"
    SEVERITY = "ACTION"
    CATEGORY = Category.ENDPOINT
    FIX_STRATEGY = FixStrategy.HUMAN_REVIEW
    AVAILABLE_SETTINGS = {}  # This rule does not support custom configuration

    DOCUMENTATION = {
        'why': '''When one inbound endpoint needs the result of another, the page orders the calls from the names that the `url` expression itself mentions. If the url only calls a function from the page `script`, and that function reads the other endpoint inside its body, the dependency is invisible: the url is built before the other endpoint has answered. The build passes and the page fails to open, with `Unknown Variable found: <endpoint>` in the debug log. Naming the endpoint in the url expression, even just to pass a value into the function, makes the dependency visible again.''',
        'catches': [
            'An inbound endpoint `url` that calls a page script function which reads another inbound endpoint inside itself',
            'The same dependency reached through a second page function called by the first',
            'Endpoints marked `deferred` are skipped, because they are not called while the page loads'
        ],
        'examples': '''**Example violation:**

```json
{
  "script": "<% var buildQuery = function() { return '/data?query=' + string:urlEncode('SELECT worker FROM allWorkers WHERE worker in (' + getCurrentUser.id + ')'); }; %>",
  "endPoints": [
    { "name": "getCurrentUser", "baseUrlType": "workday-common", "url": "/workers/me" },
    {
      "name": "getWorker",
      "baseUrlType": "workday-wql",
      "url": "<% buildQuery() %>"  // ❌ Nothing here says that getCurrentUser must answer first
    }
  ]
}
```

**Fix:**

```json
{
  "script": "<% var buildQuery = function(workerId) { return '/data?query=' + string:urlEncode('SELECT worker FROM allWorkers WHERE worker in (' + workerId + ')'); }; %>",
  "endPoints": [
    { "name": "getCurrentUser", "baseUrlType": "workday-common", "url": "/workers/me" },
    {
      "name": "getWorker",
      "baseUrlType": "workday-wql",
      "url": "<% buildQuery(getCurrentUser.id) %>"  // ✅ The url names getCurrentUser, so it is called first
    }
  ]
}
```''',
        'recommendation': 'Pass the value into the function from the `url` expression (`buildQuery(getCurrentUser.id)`) instead of reading the other endpoint inside the function body.'
    }

    def get_description(self) -> str:
        """Get rule description."""
        return self.DESCRIPTION

    def visit_pmd(self, pmd_model: PMDModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """Check each inbound endpoint url for dependencies hidden inside page functions."""
        endpoints = [e for e in (pmd_model.inboundEndpoints or []) if isinstance(e, dict)]
        if len(endpoints) < 2:
            return

        functions = page_functions(parse_script_value(pmd_model.script))
        if not functions:
            return

        endpoint_names = {e.get('name') for e in endpoints if e.get('name')}

        for index, endpoint in enumerate(endpoints):
            if endpoint.get('deferred') is True:
                continue
            url_ast = parse_script_value(endpoint.get('url'))
            if url_ast is None:
                continue

            name = endpoint.get('name')
            named_in_url = referenced_names(url_ast)
            for function_name in sorted(named_in_url & set(functions)):
                parameters, _ = functions[function_name]
                hidden = (names_read_through(function_name, functions) & endpoint_names) - parameters - named_in_url - {name}
                for other in sorted(hidden):
                    yield self._create_finding(
                        message=f"Inbound endpoint '{name}' builds its url with {function_name}(), which reads endpoint "
                                f"'{other}' inside itself. The page orders endpoint calls from the names in the url "
                                f"expression, so this url is built before '{other}' has answered and the page fails in "
                                f"the tenant with \"Unknown Variable found: {other}\". Pass the value in from the url "
                                f"instead, for example {function_name}({other}.id).",
                        file_path=pmd_model.file_path,
                        line=self.get_field_after_entity_line_number(pmd_model, 'name', name, 'url') if name else 1,
                        path=endpoint_jsonpath('inbound', name, index=index, subkey='url'),
                    )

    def visit_pod(self, pod_model: PodModel, context: ProjectContext) -> Generator[Finding, None, None]:
        """PODs have no page-level script, so there is nothing to hide a dependency in."""
        yield from ()
