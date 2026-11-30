# 案例：一份「脏」订单表从 82.6 分到 95.0 分

> 说明：本案例用的是 `examples/make_example.py` 生成的**合成数据**，不是真实客户数据。它只用于演示流程，不代表任何真实业务结论。

## 输入
- 文件：`examples/messy_orders.csv`（166 行 × 8 列）
- 人为植入的问题：重复行、缺失值、混合类型金额（含千分位/货币符号）、首尾空白、两种日期格式、前导零编号、1 行字段数异常、单一值列。

## 第一步：体检（csv-audit）
- 质量分：**82.6 / 100**
- 主要问题：
  - 1 行字段数与表头不一致（高）
  - 5 行完全重复（中）
  - 缺失单元格 16.4%（中）
  - 1 列混合类型：`amount`（中）
  - 9 个单元格含首尾空白（低）
  - 2 列只有一个取值：`region`、`note`（低）
  - 1 列存在前导零：`order_id`（低）

## 第二步：安全清洗（csv-clean）
```bash
python3 csv_clean.py examples/messy_orders.csv \
  --out examples/report/orders_clean.csv --dedupe --drop-empty --numbers
```
实际改动：

| 操作 | 结果 |
|---|---|
| 规整行形状 | 1 行补齐/截断（有警告） |
| 去首尾空白 | 9 个单元格 |
| 空值占位符归一 | 26 个单元格 |
| 数字归一 | 16 个单元格（去掉千分位/货币符号） |
| 去重 | 5 行 |
| 输出 | 161 行 × 8 列 |

## 第三步：再体检
- 质量分：**95.0 / 100**（+12.4）
- 重复行 0、字段数异常 0、混合类型 0
- 仍存在的问题：缺失 16.5%（**未做任何填充或猜测**）、单一值列、前导零编号、高基数列。

## 结论
- 机械性、可解释的问题可以快速处理，并留下完整变更记录。
- 需要业务判断的问题（缺失值怎么补、重复行是否业务合理）不会被工具擅自处理，交给客户确认。
- 原始文件全程未修改，可随时对照。

## 复现
```bash
# 在仓库根目录执行
python3 examples/make_example.py
python3 csv_audit.py examples/messy_orders.csv --out examples/report
python3 csv_clean.py examples/messy_orders.csv --out examples/report/orders_clean.csv --dedupe --drop-empty --numbers
python3 csv_audit.py examples/report/orders_clean.csv --out examples/report/after
```

## 产物
- 清洗前报告：`examples/report/messy_orders.audit.html`
- 清洗后报告：`examples/report/after/orders_clean.audit.html`
- 变更日志：`examples/report/orders_clean.changes.json`
- 清洗后数据：`examples/report/orders_clean.csv`
