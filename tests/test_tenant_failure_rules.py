"""Unit tests for the rules that catch pages which build cleanly and then fail, or quietly misbehave, in the tenant.

Covers PMDOnLoadWidgetReferenceRule, EndpointHiddenDependencyRule, GridSortableColumnContainerCellRule and
InstanceListSelectedValuesWithoutValuesRule, plus the shared script reference helpers they are built on.
"""

from parser.models import PMDModel, PodModel, ProjectContext
from parser.rules.structure.endpoints.endpoint_hidden_dependency import EndpointHiddenDependencyRule
from parser.rules.structure.shared.script_references import (
    declared_names, names_read_through, page_functions, parse_script_value, referenced_names, strip_script_wrappers,
)
from parser.rules.structure.validation.pmd_onload_widget_reference import PMDOnLoadWidgetReferenceRule
from parser.rules.structure.widgets.grid_sortable_column_container_cell import GridSortableColumnContainerCellRule
from parser.rules.structure.widgets.instance_list_selected_values_without_values import (
    InstanceListSelectedValuesWithoutValuesRule,
)


def run(rule, **page):
    """Analyze one PMD page built from keyword fields and return the findings."""
    data = {"pageId": "testPage", "file_path": "test.pmd"}
    data.update(page)
    context = ProjectContext()
    context.pmds = {"testPage": PMDModel(**data)}
    return list(rule.analyze(context))


def body(*children):
    return {"body": {"type": "section", "children": list(children)}}


class TestScriptReferences:
    """The AST helpers every rule in this file relies on."""

    def test_strip_script_wrappers(self):
        assert strip_script_wrappers("<% a.b %>") == "a.b"
        assert strip_script_wrappers("plain text") is None
        assert strip_script_wrappers("Hello <% name %>") is None
        assert strip_script_wrappers(None) is None

    def test_referenced_names_ignores_member_names(self):
        ast = parse_script_value("<% header.setValue(n1.value + n2.value); %>")
        assert referenced_names(ast) == {"header", "n1", "n2"}

    def test_referenced_names_ignores_string_content(self):
        ast = parse_script_value("<% var label = 'total is here'; %>")
        assert "total" not in referenced_names(ast)

    def test_referenced_names_reads_template_literal_interpolations(self):
        ast = parse_script_value("<% `SELECT x WHERE y in ({{getCurrentUser.id}})` %>")
        assert referenced_names(ast) == {"getCurrentUser"}

    def test_declared_names_covers_variables_and_parameters(self):
        ast = parse_script_value("<% var f = function(x, y) { let z = x; return z; }; const g = (p) => p; %>")
        assert declared_names(ast) == {"f", "x", "y", "z", "g", "p"}

    def test_page_functions_finds_function_and_arrow_forms(self):
        ast = parse_script_value("<% var f = function(x) { return x; }; const g = (p, q) => p + q; var n = 1; %>")
        functions = page_functions(ast)
        assert set(functions) == {"f", "g"}
        assert functions["f"][0] == {"x"}
        assert functions["g"][0] == {"p", "q"}

    def test_names_read_through_follows_calls_between_page_functions(self):
        ast = parse_script_value(
            "<% var inner = function() { return getUser.id; }; var outer = function(a) { return inner() + a; }; %>")
        assert "getUser" in names_read_through("outer", page_functions(ast))

    def test_names_read_through_survives_recursion(self):
        ast = parse_script_value("<% var loop = function(n) { return loop(n) + getUser.id; }; %>")
        assert "getUser" in names_read_through("loop", page_functions(ast))

    def test_unparseable_script_yields_nothing(self):
        assert parse_script_value("<% this is ((( not script %>") is None
        assert referenced_names(None) == set()
        assert page_functions(None) == {}


class TestPMDOnLoadWidgetReferenceRule:

    def test_metadata(self):
        rule = PMDOnLoadWidgetReferenceRule()
        assert rule.SEVERITY == "ACTION"
        assert rule.get_description() == rule.DESCRIPTION

    def test_widget_method_call_in_onload_is_flagged(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% total.setValue(getAmounts.data[0].amount); %>",
            presentation=body({"type": "text", "id": "total"}),
        )
        assert len(findings) == 1
        assert "'total'" in findings[0].message
        assert "Unknown Variable found: total" in findings[0].message
        assert findings[0].severity == "ACTION"
        assert findings[0].path == "$.onLoad"

    def test_several_widgets_are_reported_in_one_finding(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% pageVariables.sum = n1.value + n2.value; %>",
            presentation=body({"type": "number", "id": "n1"}, {"type": "number", "id": "n2"}),
        )
        assert len(findings) == 1
        assert "'n1', 'n2'" in findings[0].message

    def test_nested_widget_is_found(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% inner.setVisible(false); %>",
            presentation=body({"type": "section", "id": "outer", "children": [{"type": "text", "id": "inner"}]}),
        )
        assert len(findings) == 1

    def test_page_variables_only_is_clean(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% pageVariables.total = getAmounts.data[0].amount; %>",
            presentation=body({"type": "text", "id": "total", "value": "<% pageVariables.total %>"}),
        )
        assert findings == []

    def test_property_named_like_a_widget_is_clean(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% pageVariables.x = getAmounts.total; %>",
            presentation=body({"type": "text", "id": "total"}),
        )
        assert findings == []

    def test_local_variable_named_like_a_widget_is_clean(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% var total = 4; pageVariables.x = total; %>",
            presentation=body({"type": "text", "id": "total"}),
        )
        assert findings == []

    def test_widget_id_inside_a_string_is_clean(self):
        findings = run(
            PMDOnLoadWidgetReferenceRule(),
            onLoad="<% pageVariables.label = 'total'; %>",
            presentation=body({"type": "text", "id": "total"}),
        )
        assert findings == []

    def test_page_without_onload_is_clean(self):
        assert run(PMDOnLoadWidgetReferenceRule(), presentation=body({"type": "text", "id": "total"})) == []


FUNCTION_READS_ENDPOINT = "<% var buildQuery = function() { return '/data?worker=' + getCurrentUser.id; }; %>"
FUNCTION_TAKES_VALUE = "<% var buildQuery = function(workerId) { return '/data?worker=' + workerId; }; %>"
CURRENT_USER = {"name": "getCurrentUser", "url": "/workers/me"}


class TestEndpointHiddenDependencyRule:

    def test_metadata(self):
        rule = EndpointHiddenDependencyRule()
        assert rule.SEVERITY == "ACTION"
        assert rule.get_description() == rule.DESCRIPTION

    def test_function_that_reads_endpoint_inside_itself_is_flagged(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script=FUNCTION_READS_ENDPOINT,
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery() %>"}],
        )
        assert len(findings) == 1
        assert "'getWorker'" in findings[0].message
        assert "buildQuery()" in findings[0].message
        assert "Unknown Variable found: getCurrentUser" in findings[0].message
        assert findings[0].path == "$.inboundEndpoints[?(@.name=='getWorker')].url"

    def test_dependency_through_a_second_function_is_flagged(self):
        script = ("<% var workerId = function() { return getCurrentUser.id; }; "
                  "var buildQuery = function() { return '/data?worker=' + workerId(); }; %>")
        findings = run(
            EndpointHiddenDependencyRule(),
            script=script,
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery() %>"}],
        )
        assert len(findings) == 1

    def test_arrow_function_is_flagged(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script="<% const buildQuery = () => '/data?worker=' + getCurrentUser.id; %>",
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery() %>"}],
        )
        assert len(findings) == 1

    def test_value_passed_in_from_the_url_is_clean(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script=FUNCTION_TAKES_VALUE,
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery(getCurrentUser.id) %>"}],
        )
        assert findings == []

    def test_endpoint_also_named_in_the_url_is_clean(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script=FUNCTION_READS_ENDPOINT,
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery() + getCurrentUser.id %>"}],
        )
        assert findings == []

    def test_parameter_named_like_an_endpoint_is_clean(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script="<% var buildQuery = function(getCurrentUser) { return '/data?worker=' + getCurrentUser.id; }; %>",
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery(pageVariables.user) %>"}],
        )
        assert findings == []

    def test_deferred_endpoint_is_skipped(self):
        findings = run(
            EndpointHiddenDependencyRule(),
            script=FUNCTION_READS_ENDPOINT,
            inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "deferred": True, "url": "<% buildQuery() %>"}],
        )
        assert findings == []

    def test_plain_url_and_missing_script_are_clean(self):
        rule = EndpointHiddenDependencyRule()
        assert run(rule, inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "<% buildQuery() %>"}]) == []
        assert run(rule, script=FUNCTION_READS_ENDPOINT,
                   inboundEndpoints=[CURRENT_USER, {"name": "getWorker", "url": "/workers"}]) == []


def grid(*columns):
    return {"type": "grid", "id": "workersGrid", "columns": list(columns)}


SECTION_CELL = {"type": "section", "children": [{"type": "text", "id": "workerName"}, {"type": "text", "id": "workerId", "visible": False}]}


class TestGridSortableColumnContainerCellRule:

    def test_metadata(self):
        rule = GridSortableColumnContainerCellRule()
        assert rule.SEVERITY == "ACTION"
        assert rule.get_description() == rule.DESCRIPTION

    def test_sortable_column_with_section_cell_is_flagged(self):
        findings = run(
            GridSortableColumnContainerCellRule(),
            presentation=body(grid({"type": "column", "columnId": "workerColumn", "sortableAndFilterable": True, "cellTemplate": SECTION_CELL})),
        )
        assert len(findings) == 1
        assert "'workerColumn'" in findings[0].message
        assert "'workersGrid'" in findings[0].message
        assert "section" in findings[0].message
        assert findings[0].path.endswith(".columns[0].cellTemplate")

    def test_sortable_column_with_fieldset_cell_is_flagged(self):
        cell = {"type": "fieldSet", "children": [{"type": "text", "id": "workerName"}]}
        findings = run(
            GridSortableColumnContainerCellRule(),
            presentation=body(grid({"type": "column", "columnId": "workerColumn", "sortableAndFilterable": "true", "cellTemplate": cell})),
        )
        assert len(findings) == 1
        assert "fieldSet" in findings[0].message

    def test_only_the_wrapped_column_is_flagged(self):
        findings = run(
            GridSortableColumnContainerCellRule(),
            presentation=body(grid(
                {"type": "column", "columnId": "nameColumn", "sortableAndFilterable": True, "cellTemplate": {"type": "text", "id": "name"}},
                {"type": "column", "columnId": "workerColumn", "sortableAndFilterable": True, "cellTemplate": SECTION_CELL},
            )),
        )
        assert len(findings) == 1
        assert "'workerColumn'" in findings[0].message

    def test_direct_value_cell_is_clean(self):
        findings = run(
            GridSortableColumnContainerCellRule(),
            presentation=body(grid({"type": "column", "columnId": "nameColumn", "sortableAndFilterable": True, "cellTemplate": {"type": "text", "id": "name"}})),
        )
        assert findings == []

    def test_section_cell_that_is_not_sortable_is_clean(self):
        findings = run(
            GridSortableColumnContainerCellRule(),
            presentation=body(grid({"type": "column", "columnId": "workerColumn", "cellTemplate": SECTION_CELL})),
        )
        assert findings == []

    def test_pod_grid_is_checked(self):
        pod = PodModel(podId="testPod", file_path="test.pod", seed={
            "template": grid({"type": "column", "columnId": "workerColumn", "sortableAndFilterable": True, "cellTemplate": SECTION_CELL})})
        context = ProjectContext()
        context.pods = {"testPod": pod}
        assert len(list(GridSortableColumnContainerCellRule().analyze(context))) == 1


class TestInstanceListSelectedValuesWithoutValuesRule:

    def test_metadata(self):
        rule = InstanceListSelectedValuesWithoutValuesRule()
        assert rule.SEVERITY == "ACTION"
        assert rule.get_description() == rule.DESCRIPTION

    def test_selected_values_over_empty_list_is_flagged(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "instanceList", "id": "savedWorker", "values": [], "selectedValues": "<% [getRecord.worker.id] %>"}),
        )
        assert len(findings) == 1
        assert "'savedWorker'" in findings[0].message
        assert "selectedValuesAndDescriptors" in findings[0].message
        assert findings[0].path.endswith(".selectedValues")

    def test_selected_values_over_empty_list_script_is_flagged(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "instanceList", "id": "savedWorker", "values": "<% [] %>", "selectedValues": "<% [getRecord.worker.id] %>"}),
        )
        assert len(findings) == 1

    def test_selected_values_and_descriptors_is_clean(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "instanceList", "id": "savedWorker", "values": [],
                               "selectedValuesAndDescriptors": "<% [{'id': getRecord.worker.id, 'descriptor': getRecord.worker.descriptor}] %>"}),
        )
        assert findings == []

    def test_filled_values_is_clean(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "instanceList", "id": "savedWorker", "values": "<% getWorkers.data %>", "selectedValues": "<% [getRecord.worker.id] %>"}),
        )
        assert findings == []

    def test_missing_values_is_not_flagged(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "instanceList", "id": "savedWorker", "selectedValues": "<% [getRecord.worker.id] %>"}),
        )
        assert findings == []

    def test_other_widget_types_are_ignored(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body({"type": "dropdown", "id": "savedWorker", "values": [], "selectedValues": "<% ['a'] %>"}),
        )
        assert findings == []

    def test_instance_list_inside_a_grid_cell_is_found(self):
        findings = run(
            InstanceListSelectedValuesWithoutValuesRule(),
            presentation=body(grid({"type": "column", "columnId": "workerColumn",
                                    "cellTemplate": {"type": "instanceList", "id": "rowWorker", "values": [], "selectedValues": "<% [row.worker.id] %>"}})),
        )
        assert len(findings) == 1
