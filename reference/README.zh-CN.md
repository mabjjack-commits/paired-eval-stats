# 与 SciPy 1.17.0 的可选对照

[English](README.md) · [实测记录](result.json) · [固定依赖版本](requirements.txt)

记录使用 paired-eval-stats 0.3.0 的源码 [`d4932fd`](https://github.com/mabjjack-commits/paired-eval-stats/tree/d4932fd00e8dee649d871e1b72f534f3e87d7bed)，实测环境为 macOS 26.6.2 arm64、CPython 3.12.15。脚本生成临时合成 CSV，通过当前源码目录的 `python -m paired_eval_stats` 入口读取 JSON 报告。运行对照时无需联网。

## 从仓库根目录复现

请在全新源码目录中使用独立的 CPython 3.12 虚拟环境。科学计算依赖要求 Python ≥3.11，系统须有对应的 PyPI 二进制包。本次使用的 arm64 构建要求 macOS 14 或更新版本。其他平台和解释器尚未实测。只有安装依赖需要网络。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: -r reference/requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -I reference/check.py
```

成功时输出 JSON 并退出 0。校验失败或依赖缺失时退出非零。不同构建的末位浮点数可能不同，请按下文容差核对结果。对照仅随仓库源码提供，产品运行依赖和原有的 `python3 -m unittest discover -s tests` 均保持不变。

## 对照范围

对独立的二元配对，g 为改善数（0→1），l 为恶化数（1→0），m = g+l。零假设下每个不一致对的方向等可能。给定 m > 0，使用 [binomtest](https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.stats.binomtest.html) 和参数 `k=g, n=m, p=0.5, alternative="two-sided"`。本次仅对该对称零假设使用含端点的较小尾概率乘二、上限为 1 的公式。未变化的配对不计入 m。

[脚本](check.py) 用 `math.comb` 独立计数，靠近中心时从 2ᵐ 减去中间区域的计数。全部 16 组未分组数据的 `p_decimal` 均与整数计数在最终除法时舍入到 17 位有效数字的结果一致。结果键依次是改善数、恶化数和不变数。10 组常规浮点结果与 SciPy 的最大相对差为 1.69 × 10⁻¹⁵，相对容差 10⁻¹²、绝对容差为 0。将 5/1 交换方向并加 20 对不变样本，p 仍为 0.21875。

### 浮点边界

5 个次正规数或下溢案例另行检查，允许与舍入结果相差至多一个 binary64 最小正数，同时仍须通过独立整数复算。若 m 个变化全部同向，数学概率为 2¹⁻ᵐ。本次记录如下。

| m | SciPy | CLI p_value | CLI p_decimal |
| ---: | ---: | ---: | ---: |
| 1075 | 0.0 | 5e-324 | 4.9406564584124654E-324 |
| 1076 | 0.0 | null | 2.4703282292062327E-324 |
| 20000 | 0.0 | null | 5.0247761153974892E-6021 |

单侧尾概率可能在乘二前已舍入为零。m = 1075 时双尾值为 2⁻¹⁰⁷⁴。极小概率请使用十进制解析器读取字符串，显示为零不能说明事件不可能发生。

m = 0 时 CLI 约定 p = 1，SciPy 要求 n 为正数。存在分组时 CLI 不计算独立配对的 McNemar 检验。这两种情况均不计入相对误差。本次未对照重采样区间、连续指标或实际业务效果。
