# About this build

This documentation was built on **2026-12-23 15:53 UTC** from commit 2148ea1 on branch main, for **hearing 0.0.30** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.30) is behind the latest release on PyPI (0.0.31): `pip install hearing` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 2148ea14a0bcae30974c8ced341c87d8cf7971ba |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 51374041848                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 2148ea14a0bcae30974c8ced341c87d8cf7971ba (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.28  |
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

Latest release: 0.0.31, newer than the documented version (0.0.30).

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout 2148ea14a0bcae30974c8ced341c87d8cf7971ba
pip install "epythet==0.2.28"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
