# About this build

This documentation was built on **2026-12-20 22:19 UTC** from commit 4845f37 on branch main, for **hearing 0.0.19** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.19) is behind the latest release on PyPI (0.0.20): `pip install hearing` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 4845f3764df5d5fd9ba6f91b45a78132bef0ada4 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 50687544859                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 4845f3764df5d5fd9ba6f91b45a78132bef0ada4 (in the history of the built commit) |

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

Latest release: 0.0.20, newer than the documented version (0.0.19).

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout 4845f3764df5d5fd9ba6f91b45a78132bef0ada4
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
