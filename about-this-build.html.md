# About this build

This documentation was built on **2026-12-23 12:03 UTC** from commit 5f34827 on branch main, for **hearing 0.0.28** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.28) is behind the latest release on PyPI (0.0.29): `pip install hearing` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 5f348271aed29e3ce85070594af23940d810b62b |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 51327148168                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 5f348271aed29e3ce85070594af23940d810b62b (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #4d4b9e                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.29, newer than the documented version (0.0.28).

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout 5f348271aed29e3ce85070594af23940d810b62b
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
