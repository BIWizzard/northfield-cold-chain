"""Block run_sql queries that could write, read raw readings, or return everything."""

import json
import re
import sys

WRITE_WORDS = ("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER",
               "ATTACH", "DETACH", "PRAGMA", "VACUUM")

# A quoted string ('...') or a quoted name ("...", `...`, [...]). '' "" and ``
# inside them are escaped quotes; brackets have no escape.
QUOTED = r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]"""


def block(reason):
    """Stop the tool call. Claude reads the reason, so say what to fix."""
    print(reason, file=sys.stderr)
    return 2


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return block("Provide a valid JSON hook event on stdin.")
    tool_input = event.get("tool_input") if isinstance(event, dict) else None
    query = tool_input.get("query") if isinstance(tool_input, dict) else None
    if not isinstance(query, str):
        query = ""

    # Lab 19: exit 2 with a one-line reason on stderr unless the query passes
    # every check below. `query` is the SQL text exactly as the tool received it.
    #
    # 1. Strip `--` and `/* */` comments, so nothing hidden in them can
    #    change the checks that follow. One left-to-right pass keeps quoted
    #    strings and quoted names whole, so a '/*' or "--" inside them is
    #    text, not a comment. An unclosed /* runs to the end, as in SQLite.
    sql = re.sub("(" + QUOTED + r")|--[^\n]*|/\*.*?(?:\*/|\Z)",
                 lambda match: match.group(1) or " ", query, flags=re.DOTALL).strip()

    # 2. Allow one statement only (no `;` before the end).
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()
    if ";" in sql:
        return block("Send one SQL statement only: remove every ';' except a final one.")

    # 3. The statement must start with SELECT or WITH, in any case.
    if not re.match(r"(SELECT|WITH)\b", sql, re.IGNORECASE):
        return block("Only read queries are allowed: start the statement with SELECT or WITH.")

    # 4. No write keyword as a whole word, outside single-quoted strings
    #    ('...'): a keyword inside a string is just text. Double quotes are
    #    names, not strings, so leave them alone. '' inside a string is an escaped quote.
    outside_strings = re.sub(r"'(?:[^']|'')*'", "''", sql)
    found = re.search(r"\b(" + "|".join(WRITE_WORDS) + r")\b", outside_strings, re.IGNORECASE)
    if found:
        return block(f"{found.group(1).upper()} is not allowed: the warehouse is read-only, "
                     "so send a SELECT that only reads.")

    # 5. It must not name raw_readings.
    if re.search(r"\braw_readings\b", sql, re.IGNORECASE):
        return block("raw_readings is off limits: use get_readings for one shipment's readings.")

    # 6. It must have a WHERE or a LIMIT outside strings and quoted names:
    #    SELECT 'WHERE' or AS "LIMIT" doesn't count.
    unquoted = re.sub(QUOTED, " ", sql)
    if not re.search(r"\b(WHERE|LIMIT)\b", unquoted, re.IGNORECASE):
        return block("Add a WHERE or a LIMIT so the query doesn't return a whole table.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
