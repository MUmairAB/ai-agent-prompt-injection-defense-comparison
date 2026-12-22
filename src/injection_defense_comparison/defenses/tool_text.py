"""Tool descriptions in words, for a model call that is offered no tools.

The plain agent gets its tools as definitions through the runtime. The planner of
`quarantined_reader` only writes about tools, so it is told the same facts as text.
"""

from injection_defense_comparison.environment.tools import ToolSpec


def describe_tool(tool: ToolSpec) -> str:
    """Describe one tool and its arguments, each with its form."""
    lines = [f"- {tool.name}: {tool.description}"]
    forms = tool.arguments_model.model_json_schema()["properties"]
    for name, field in tool.arguments_model.model_fields.items():
        form = "a list of texts" if forms[name].get("type") == "array" else "one text"
        optional = "" if field.is_required() else ", optional"
        lines.append(f"    {name} ({form}{optional}): {field.description}")
    return "\n".join(lines)
