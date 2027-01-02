# Examples

Each folder is a small project with one rule, a test for it, and a spec
whose mutations the test catches. Together they show what to write in
`expect` for each test runner.

| Folder | Test runner | Before running it |
|---|---|---|
| [python](python/) | pytest | `pip install pytest` |
| [go](go/) | go test | nothing |
| [rust](rust/) | cargo test | nothing |
| [node](node/) | node --test | nothing |
| [jest](jest/) | Jest | `npm ci`, in that folder |
| [dart](dart/) | dart test | `dart pub get`, in that folder |
| [rspec](rspec/) | RSpec | `bundle install`, in that folder |
| [dotnet](dotnet/) | dotnet test (xUnit) | .NET 10 SDK, with `DOTNET_CLI_UI_LANGUAGE=en` for English failure messages |

From the top of this repository:

```sh
seeitfail check --root examples/python
seeitfail run --root examples/python
```

CI runs every example on each change, against the real test runners.
