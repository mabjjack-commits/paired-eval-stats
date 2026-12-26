# CI builds / CI 构建

The [lock](ci-build.txt) is for maintainers. Normal installation follows the project README. It does not require the optional reference packages.

* The matrix runs the source tests and installed CLI on Python 3.9, 3.12 and 3.14. Create the runtime venv **before** switching the 3.9 job to Python 3.12 for packaging. Python 3.9 is end-of-life. Its last compatible build tools lack later fixes. The other jobs build on their own interpreters.
* Build only with CPython 3.12 or 3.14 on Ubuntu or macOS. From a clean checkout, use the commands below. The first pip is bundled with Python. The lock covers the builder, including pip and transitive dependencies. The runner image, Python patch versions and bundled bootstrap tools can still change.
* The frontend checks build requirements without creating another environment. It builds a source distribution followed by a universal wheel from that distribution. The clean runtime installs only that wheel with index access and dependency resolution disabled.

```sh
work=$(mktemp -d)
python3.12 -m venv "$work/builder"
builder="$work/builder/bin/python"
"$builder" -I -m pip --isolated install --disable-pip-version-check --no-cache-dir \
  --index-url https://pypi.org/simple --only-binary=:all: --require-hashes \
  --force-reinstall -r .github/ci-build.txt
"$builder" -I -m pip check
PIP_NO_INDEX=1 "$builder" -I -m build --no-isolation
python3.12 -m venv "$work/runtime"
"$work/runtime/bin/python" -I -m pip install --no-index --no-deps dist/*-py3-none-any.whl
"$work/runtime/bin/python" -I -m pip check
```

To refresh, review each release at `https://pypi.org/pypi/NAME/VERSION/json`. Verify Python support, dependencies, advisories and the SHA-256 of the non-yanked `py3-none-any.whl` against `urls[].digests.sha256`. Check the official [checkout](https://github.com/actions/checkout/tags) and [setup-python](https://github.com/actions/setup-python/tags) tags against their full commits. Update the version comments too. Retest the full matrix.

## 中文

[依赖锁](ci-build.txt) 仅用于维护者构建。普通安装沿用项目 README，无需安装可选参考库。

* 三个任务分别用 Python 3.9、3.12、3.14 跑源码测试并验证安装后的 CLI。3.9 已停止维护，其兼容的旧构建工具缺少后续修复。因此先创建 3.9 运行环境，再切到 3.12 构建通用 wheel。另两个任务使用各自版本构建。
* 在干净源码目录执行上方命令。构建环境适用 Ubuntu 或 macOS 的 CPython 3.12、3.14。首个 pip 由解释器提供，安装后构建环境中的 pip 和传递依赖均按哈希锁定。运行器镜像、解释器补丁版本及自带引导工具仍可能变化。
* 构建前端直接检查现有环境，先构建源码发行包，再从源码包生成 wheel。独立运行环境只安装这个 wheel，关闭索引和依赖解析。
* 更新时从上述 PyPI 接口核对 Python 版本约束、依赖、安全公告、撤回状态和实际下载文件的 SHA-256。按官方仓库标签核实 Actions 的完整提交，连同版本注释一起更新，然后重跑三个版本。
