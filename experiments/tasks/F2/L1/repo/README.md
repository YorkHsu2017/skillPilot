# confcheck

Validate JSON-like configuration data against a small schema language.
Standard library only; must run on Python 3.8+. Run the tests with `python -m unittest`.

## API

`confcheck.validate(data, schema) -> (normalized, errors)`

- `normalized` is a deep copy of `data` with defaults filled in. It is returned even when
  there are errors. The input `data` and `schema` are never mutated.
- `errors` is a list of strings `"<path>: <message>"`, sorted ascending as plain strings.
  It is empty when the data is valid.

## Schema language

A schema node is a dict with a `"type"`: one of `object`, `array`, `string`, `integer`,
`number`, `boolean`. A node without `"type"` accepts anything.

- `object` nodes may have `"properties"` (key -> schema), `"required"` (list of keys), and
  `"additional"` (bool, default `false`: keys not in `properties` are errors).
  When `additional` is `true`, extra keys are copied unchanged.
- `array` nodes may have `"items"`: the schema for every element.
- Any property schema may have `"default"`: used when that key is absent from its object.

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
- When a node has the wrong type, its children are not checked.
- An absent key that has a `"default"` gets a deep copy of the default in `normalized`
  and is never reported as missing, even if it is listed in `required`.
- A key that is present with an invalid value is still reported (defaults do not replace it).
