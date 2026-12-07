# envconf

Load configuration from environment variables and validate it against a small schema
language. Standard library only; must run on Python 3.8+. Run the tests with
`python -m unittest`.

## API

`envconf.load(env: Mapping[str, str], schema, prefix="APP") -> (config, errors)`

- `config` is a new nested dict built from the environment, with defaults filled in. It is
  returned even when there are errors. Neither `env` nor `schema` is mutated.
- `errors` is a list of strings `"<path>: <message>"`, sorted ascending as plain strings.

## From environment to data

- Only variables whose name starts with `PREFIX + "__"` are used (case-sensitive prefix).
  The rest of the name is split on `__` and lowercased: `APP__SERVER__PORT` -> `server.port`.
- Each value is a string and is converted according to the schema node at its path:

| type | accepted text | result |
| --- | --- | --- |
| `string` | anything | unchanged |
| `integer` | optional sign + digits, surrounding whitespace allowed (`" 42"`, `"-7"`) | int |
| `number` | anything `float()` accepts except `nan`/`inf` | int if it is an integer literal, else float |
| `boolean` | `true/false/yes/no/1/0`, case-insensitive | bool |
| `array` | comma-separated; items trimmed and converted by `items`; empty string -> `[]` | list |
| no type | anything | unchanged string |

- A variable whose path is not in the schema is an `unknown key` at that path (for example
  `APP__SERVER__COLOR` -> `$.server.color`), unless the parent object has
  `"additional": true`, in which case the raw string is kept. A variable whose path goes
  *through* a non-object node (for example `APP__PORT__X` when `port` is an integer) is
  an `unknown key` at its full path.
- A variable whose path ends at an object node is an `unknown key`.

## Schema language

A schema node is a dict with a `"type"`: one of `object`, `array`, `string`, `integer`,
`number`, `boolean`. The root is always an `object`.

- `object` nodes may have `"properties"` (key -> schema), `"required"` (list of keys), and
  `"additional"` (bool, default `false`).
- `array` nodes may have `"items"`: the schema for every element.
- Any property schema may have `"default"`: used when that key is absent.

## Error rules

Paths: the root is `$`, an object key adds `.key`, an array index adds `[i]`.

| message | when |
| --- | --- |
| `expected <type>` | text cannot be converted, e.g. `$.port: expected integer`, `$.ports[1]: expected integer` |
| `missing required key` | a required key is absent; the path is where the key would be |
| `unknown key` | see above |

- Report **all** errors, not just the first.
- An absent key that has a `"default"` gets a deep copy of the default and is never
  reported as missing, even if it is listed in `required`.
- Required keys are checked in nested objects too, but only when that nested object is
  present. A nested object is present when at least one variable's path passes through it
  (even if that variable itself is an error, e.g. an unknown key below it). An object
  that is not present is reported missing only if its parent requires it, and is filled
  from its own `"default"` if it has one.
