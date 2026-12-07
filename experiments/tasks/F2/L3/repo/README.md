# confplus

Validate JSON-like configuration data against a schema language with value constraints.
Standard library only; must run on Python 3.8+. Run the tests with `python -m unittest`.

## API

`confplus.validate(data, schema) -> (normalized, errors)`

- `normalized` is a deep copy of `data` with defaults filled in. It is returned even when
  there are errors. The input `data` and `schema` are never mutated.
- `errors` is a list of strings `"<path>: <message>"`, sorted ascending as plain strings.
  It is empty when the data is valid.

## Schema language

A schema node is a dict that may have a `"type"`: one of `object`, `array`, `string`,
`integer`, `number`, `boolean`. A node without `"type"` accepts any type.

- `object` nodes may have `"properties"` (key -> schema), `"required"` (list of keys),
  `"additional"` (bool, default `false`: keys not in `properties` are errors; when `true`,
  extra keys are copied unchanged), and `"dependencies"` (see below).
- `array` nodes may have `"items"`: the schema for every element.
- Any property schema may have `"default"`: used when that key is absent from its object.

Value constraints (any node):

| keyword | applies to | message when violated |
| --- | --- | --- |
| `"enum": [...]` | any value | `value not allowed` |
| `"minimum": m` | integers and numbers | `must be >= m` |
| `"maximum": m` | integers and numbers | `must be <= m` |
| `"pattern": "regex"` | strings; the whole string must match (`re.fullmatch`) | `does not match pattern` |

`m` is printed with `str()`, e.g. `must be >= 1`, `must be <= 0.5`.
`enum` membership requires equal value **and** the same type: `True` does not match `1`,
`1.0` does not match `1`. A constraint that does not apply to the value's type is ignored
(e.g. `minimum` on a string). Every violated constraint is reported.

`"dependencies": {"tls": ["cert", "key"]}` on an object node: when key `tls` is present in
the input object (a `"default"` never triggers a dependency) and its value is neither
`None` nor `False`, each listed key must be present (keys filled from a `"default"` count
as present). Each missing one is reported as `<path>.cert: required by tls`.

## Error rules

Paths: the root is `$`, an object key adds `.key`, an array index adds `[i]`.
Example: `$.servers[0].port`.

| message | when |
| --- | --- |
| `expected <type>` | wrong type, e.g. `$.port: expected integer` |
| `missing required key` | a required key is absent; the path is where the key would be |
| `unknown key` | key not in `properties` while `additional` is false |

- Report **all** errors, not just the first.
- `bool` is not an `integer` or a `number`. A float is not an `integer`, even `3.0`.
  An integer is a valid `number`.
- When a node has the wrong type, neither its children nor its constraints are checked.
- An absent key that has a `"default"` gets a deep copy of the default in `normalized`
  and is never reported as missing, even if it is listed in `required`. Defaults are not
  validated.
