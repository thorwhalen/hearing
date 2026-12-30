# About this build

This documentation was built on **2026-12-30 10:24 UTC** from commit a86a183 on branch main, for **hearing 0.0.31** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a86a183e6579000f84857c1b0230ac0d30848dc4 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 52730021709                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | a86a183e6579000f84857c1b0230ac0d30848dc4 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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

Latest release: 0.0.31, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout a86a183e6579000f84857c1b0230ac0d30848dc4
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
