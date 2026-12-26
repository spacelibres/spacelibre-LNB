# SpaceLibre-LNB V1 硬件冻结记录

2026-12-27 冻结。硬件版号 **V1**，配套软件 **0.0.21**。测试阶段截至软件 0.0.20，来源为 [78d9bbf](https://github.com/spacelibres/spacelibre-LNB/commit/78d9bbf49a1a40a72747a6d12d140bca56cf893c)。Git 标签 V1 标识本次快照。历史记录留在 [CHANGELOG](../../CHANGELOG.md) 和 Git 中。

**可以询价和提交制造审核。首板订单待工厂与器件适配确认。未批准上电、性能验收或批量生产。** 目前没有证据证明整板无法加工。首板的用途正是取得实测数据，不能把尚未制造的首板实测列为下单前提。

[唯一原生工程](pcb/SpaceLibre-LNB-RF-V1/SpaceLibre-LNB-RF-V1.eprj3) · [单页电路图](pcb/V1.pdf) · [正面](pcb/V1-review/front.png) · [背面](pcb/V1-review/back.png) · [全装询价包](fabrication/V1-PCBA.zip) · [文件校验清单](V1.lock.json)

## 为什么还不能直接下单

|需在首板订单前确认|当前证据|回签或核实内容|
|---|---|---|
|J1、J2 专用按扣封装|[I-PEX 推荐图第 3 页](https://www.i-pex.com/sites/default/files/downloads/pdf/2D_MHF_7S_RECEPTACLE_20981C5.pdf#page=3)标注 Ø0.21 mm 至第二层。V1 每个端口使用两个 Ø0.10 mm 激光盲孔、Ø0.26 mm 盘，L2 引出 1.15 mm|确认信号焊盘内填铜整平、焊盘和地环开窗、钢网、插合净空及改孔适配。禁止直接改钻 Ø0.21 mm|
|四层一阶 HDI 叠层|[嘉立创 HDI 规则](https://jlcpcb.com/help/article/hdi-pcb-capabilities-faq)要求盲孔直径大于介质厚度，盘孔直径差至少 0.15 mm。名义差为 0.16 mm。0.1000 mm 孔径与 0.0994 mm 介质仅差 0.0006 mm，尚无量产公差保证|取得实际压合叠层、激光孔与对位公差、填铜工艺、50 Ω 馈线截面和同叠层试片方案。工厂提出改线时先重新评审|
|全装与机械|[126 件清单](pcb/V1-bom.csv)对应 45 行采购料。U2、U7 裸焊盘分别有 13、9 孔。J3 壳体投影下有时钟线。部分模型用于示意|按[工厂要求](fabrication/V1/README.md)确认备料、热孔盖铜、钢网、阻焊及 J3 净空、屏蔽接触、拼板与检测。客户无补焊工序|

公开能力只用于筛查。原生几何复核得到最窄布线 0.127 mm，盲孔孔边到板边最近 4.310 mm，盲孔到同网和异网过孔的最小孔边距分别为 1.050 和 0.459 mm，过孔孔边至同层异网线边最小约 0.260 mm。按原生 LINE、ARC 及 VIA 计算，只对照上述规则，未涵盖焊盘、铺铜、装配偏差和阻抗实测。复核脚本见 [check_v1_copper.py](../../tests/check_v1_copper.py)。

## 取得样板后再验证的项目

|阶段|本版能证明什么|缺失证据与操作边界|
|---|---|---|
|初次上电|[典型仿真](pcb/V1-review/simulation/heating/README.md)假定 5 V、25 °C、双面等效换热系数 12 W/(m²·K)，U2 取 1.35 W。整板稳态约 0.549 A，启动峰值约 0.572 A。三路稳压各有 10 µF 输入输出电容|500 mA 不够覆盖该工况。[ADM7170 数据表](https://www.analog.com/media/en/technical-documentation/data-sheets/ADM7170.pdf#page=4)要求全工况有效输入、输出电容均大于 3.3 µF。先核实偏压与容差、外部保护和 USB-C 许可，完成断电检查，在射频关闭下调试。V1 无独立板上过压切断|
|持续运行|50 °C 弱散热模型中，G1、U2 接触区板温约 111.3、143.8 °C。四处绝缘导热加假设 3 K/W 底壳后约 63.7、79.7 °C|固定功率热模型外推。未随板交付导热件。先验证实际机壳、G1 温度与频偏、U2 壳温、U1 和 U4 温升，禁止据此推断可持续运行|
|时钟和控制|[36 组仿真](pcb/V1-review/simulation/README.md#共参考负载试算)中 PH0 占空比无越界，J4.18 有 4 组在假设 30 pF 下略超 MCU 对照范围。外机输入标准未知|实测上电、停射频、外机带载和重锁。J4.20 高阻预留。SWD 时钟镜像保持射频关闭，完整 USB、SPI 和采样机驱动尚未上板|
|射频与记录|J1 → ADL8107 → 滤波器 → ADMV4640 → J2，单次一槽。顶层均匀馈线仿真不含按扣、盲孔和线缆。两份宽带录波与 WAV 为离线输入|按[验收表](pcb/V1-review/design-review.md)做 VNA、变频增益、噪声系数、纹波与杂散、ADC 时间戳及连续性试验。WAV 只作相对基带分析。共频不证明 UTC、采样起点、帧同步或无周跳|

## 冻结范围与复核

- 65 × 55 mm，4 层，126 件顶装。保持 U9 经 R40 供 G1 和 U5，U19 取 D3V3，U4 供 V3_RX。选频、参考、控制权、外部采样与记录职责见[系统分配](../../docs/system.md)及[时序](../../docs/receiver.md)。
- 2026-12-26 用嘉立创专业版 MCP 重开、重铺三处铜区并复查，ERC、DRC 均零项。与冻结前提交对比，483 个编号引脚的网络完全相同。四层铜、上下阻焊、顶面锡膏和板框逐图元几何相同，三份钻孔指令相同。更新了工程与图纸名称、专用封装标识和两面版本丝印。文件散列随标识及导出元数据改变。
- [原生检查记录](pcb/V1-review/V1-drc.json)的 BLOCKED 表示整机未放行。按 release_gates 和 open_items_by_stage 分阶段核实。首板见[检测顺序](pcb/V1-review/prototype.md)。电路模型、录波回归、Lean 规格和 ERC/DRC 都不能替代实物。
- [冻结清单](V1.lock.json)记录原生设计、网表、制板包、仿真和审查记录的 SHA-256。对照标签运行 `python tests/verify.py`。保留原工程 UUID，原始录波、授权资料和本机缓存均不随包分发。冻结版不得静默重写。
