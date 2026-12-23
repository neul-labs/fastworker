# Contributing to FastWorker

Thank you for your interest in contributing to FastWorker!

## Claiming an issue

1. Pick an open issue labelled [`good first issue`](https://github.com/neul-labs/fastworker/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/neul-labs/fastworker/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22). Each one has a **Where**, a **What to do** and a **Done when** section.
2. Comment **"I'd like to take this"** on the issue. If nobody else has claimed it, it is yours; no need to wait for a reply.
3. If there is no pull request or update from you within **7 days**, the issue is released and someone else may take it. Comment again if you need more time.
4. One issue per pull request. Link it with `Fixes #N`, meet every "Done when" item, and run the same checks CI runs. Small, focused pull requests are reviewed and merged quickly.
5. Want more? Each merged pull request is credited in the release notes, and contributors with merged work can list it on their [Neul Labs talent profile](https://github.com/neul-labs/talent). After a few merged pull requests we invite regular contributors to the organization's Contributors team.

## Development Setup

1. **Clone and Install**
   ```bash
   git clone https://github.com/neul-labs/fastworker.git
   cd fastworker
   uv sync --group dev
   ```

2. **Verify Installation**
   ```bash
   uv run pytest --ignore=tests/integration_test.py -v
   uv run fastworker --help
   ```

## Development Workflow

### Code Style
- Use `uv run ruff format .` for formatting
- Use `uv run ruff check fastworker tests` for linting (the same commands CI runs)
- Run `pre-commit install` once after cloning so the hooks in `.pre-commit-config.yaml` (ruff check and ruff format check) run before each commit
- Follow existing code patterns and conventions
- Add type hints where appropriate

### Testing
- Write tests for all new features and bug fixes
- Place tests in the `tests/` directory
- Ensure all tests pass with the command CI runs: `uv run pytest --ignore=tests/integration_test.py -v`
- `tests/integration_test.py` is ignored because it needs running workers
- Aim for good test coverage of new code

### Dependency audit

Run the CI vulnerability audit from the repository root with Bash and uv.
It checks the locked runtime dependencies, including all optional extras.

```bash
(
  set -euo pipefail
  requirements=$(mktemp)
  trap 'rm -f "$requirements"' EXIT
  uv export --locked --no-dev --all-extras --no-emit-project --quiet --output-file "$requirements"
  ignores=()
  while read -r advisory reason; do
    ignores+=(--ignore-vuln "$advisory")
  done < .github/pip-audit-ignore.txt
  uvx pip-audit --disable-pip --require-hashes --progress-spinner off -r "$requirements" "${ignores[@]}"
)
```

### Commits
- Use clear, descriptive commit messages
- Reference issue numbers when applicable
- Keep commits focused and atomic

## Pull Request Process

1. **Fork** the repository
2. **Create a feature branch** from `main`
3. **Make changes** with tests
4. **Ensure tests pass** and code is formatted
5. **Submit pull request** with clear description

## Reporting Issues

When reporting bugs, please include:
- Python version and environment details
- Steps to reproduce the issue
- Expected vs actual behavior
- Relevant code snippets or error messages

## Areas for Contribution

- **Documentation improvements**
- **Additional test coverage**
- **Performance optimizations**
- **New networking patterns**
- **Integration examples**

## Finding something to work on

Open work for this project is on the Neul Labs public roadmap board: https://github.com/orgs/neul-labs/projects/1 (filter by the `fastworker` repository). Each item has a priority (P0 to P2) and a size (S is under two hours, M is about a day, L is several days).

- `good first issue`: small and self-contained, a good way to learn the codebase
- `help wanted`: the maintainers would welcome a contribution
- `agent-ready`: names the files involved and has "Done when" criteria, so it suits a coding agent

Comment on an issue to claim it before you start, so nobody duplicates the work. Ask questions in this repository's [Q&A discussions](https://github.com/neul-labs/fastworker/discussions/categories/q-a).

If you'd like ongoing guidance while you contribute, see the [Open Source Mentorship Programme](https://github.com/orgs/neul-labs/discussions/1). The organization-wide [contributing guide](https://github.com/neul-labs/.github/blob/main/CONTRIBUTING.md) and [code of conduct](https://github.com/neul-labs/.github/blob/main/CODE_OF_CONDUCT.md) also apply.

## Code of Conduct

- Be respectful and constructive
- Focus on technical merit
- Help others learn and improve
- Maintain a welcoming environment

## Releasing

1. Move the `[Unreleased]` entries in `CHANGELOG.md` into a new `## [X.Y.Z] - YYYY-MM-DD` section and update the links at the bottom.
2. Tag `vX.Y.Z` and push the tag (`git tag vX.Y.Z && git push origin vX.Y.Z`). The release workflow creates a **draft** GitHub Release with that section as its notes; it fails if the section is missing.
3. Check the draft on the Releases page and click **Publish release**. Publishing starts the PyPI workflow.

## Questions?

Feel free to open an issue for questions about:
- Architecture decisions
- Implementation details
- Contribution ideas
- Development environment setup
