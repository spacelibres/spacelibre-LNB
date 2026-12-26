# 单信道 IQ 离线回放与验证

V1 冻结时的软件 0.0.21 将下表两份固定录波作为 [V1 正式回归输入](../hardware/lnb-v1/pcb/V1-review/replay.md)。真实录波运行依赖仓库内的原生 PCB、adm7170.csv 与 section.csv，三者指纹在 Rust 内锁定。先按[仿真说明](../hardware/lnb-v1/pcb/V1-review/simulation/README.md)重算并核对输出，不能只更新哈希。按下方命令执行两个通道及独立复核，旧运行编号不得复用。manifest.json 的 v1_replay 和 report.html 含未注入对照与八项人工干扰，simulation.csv 仍只保存独立的频移检查。MCP 调用 lnb_iq 返回 result.v1_replay。模型 V1-3313-MHF7S-L1-traces-only 只含两段顶层均匀馈线，未包含 MHF 7S、盲孔、L2 引出及双头线。任一原始数据、模型输入或源码指纹不同，应停止沿用旧结论。原始录波不代表本板实测。

分析程序从原始字节顺序读取，按采样时钟标记时间，不向 SDR 发射。输出包含源录波的分析结果和独立的理想接收机仿真。报告中的功率为原生数值单位，两个采集系统之间不能直接比较绝对功率。

## 数据准备

原始文件不入库。运行位置为项目根目录，既有录波和 manifest.json 可直接使用。新环境按下表准备，先核对来源与许可。SHA-256 约束原始字节，无法独立确认卫星身份。

|槽|来源与本地目录|采样与格式|内容|
|---|---|---|---|
|4|[Gupta 与 Wilson，UCSD](https://github.com/ece257b/starlink-passive-detection/tree/0708de99f7343cc5e1956d2cbd237e1c35076177/data/snippets) · data/raw/ucsd-0708de99/|50 MS/s，交错 float32，按小端解释，500 万点|中心 11575000000 Hz，100 ms。只覆盖局部频带，未见明确再分发许可。|
|6|[Qin 等，UT Austin](https://doi.org/10.1038/s44459-026-00075-6) · [数据](https://rnl-data.ae.utexas.edu/datastore/supplementaryMaterial/qin-starlink-pilots/raw-iq-data/) · data/raw/ut-qin-250-257/|250 MS/s，交错 int16 小端，1250 万点|exemplar250-257.zip 中同名 bin。50 ms，中心 12075117197.1668 Hz，保留原文件和许可。|

每个目录的 manifest.json 按 [读取器](../tools/iq/src/analysis.rs) 强校验。kind 为 third_party_recording，id 为目录名，payload 为原始文件名，files 下该文件对应 bytes 和 sha256。sample_rate_Hz、center_Hz、project_slot、expected、dtype、iq_order 分别表示采样率、中心频率、槽号、复样本数、分量格式（<f4 或 <i2）与 IQ 顺序。采集缺失项按 [质量规范](quality.md) 处理。不允许重新标注采集中心以消除残差。

## 运行

在干净检出的项目根目录执行以下 PowerShell 命令。先准备 [依赖](verification.md)，仅真实录波独立复核需要 NumPy。

~~~powershell
$env:LNB_COMMIT = git rev-parse HEAD
cargo build --release --locked --features mcp --bin iq --bin lnb-mcp
.\target\release\iq.exe 4 run01
.\target\release\iq.exe 6 run01
python tests/check_recordings.py run01
~~~

Linux 使用 ./target/release/iq。运行编号 1～48 位 ASCII 字母、数字、短横线或下划线。每次换新编号，成功时 stdout 仅返回清单路径。错误写入 stderr，退出码非零。输出位于 data/derived/iq-槽号-编号/，已有目录不会覆盖。未设置构建时环境变量 LNB_COMMIT 的临时构建其 commit 字段为空，不用于正式追溯。

|文件|含义|
|---|---|
|manifest.json|完成标志，源哈希、版本、样本数、功率与解析参数、仿真假设、产物校验码。缺失时不能当作有效结果|
|report.html、waterfall.png|离线浏览，保持同一目录。上下两端为开始、结束，按线性功率分组后相对全带均值显示，颜色裁剪至 ±12 dB|
|psd.csv|相对录波中心的有符号 Hz，双边线性功率谱密度（原生单位平方/Hz）|
|offset.csv|窗口中点秒、中心 ±150 kHz 搜索区内最强谱峰 Hz、实际观测时长倒数 Hz。无能量时频偏留空|
|simulation.csv|窗口起点秒、已知注入频移 Hz、利用未扰动原波形恢复的频移 Hz。只表示仿真|

## 计算方法及边界

1. 4096 点周期 Hann 窗，步长 4096。最后一块右补零，只累计有效窗能量；单点尾块权重为 1。累加 FFT 模方后除以采样率和总窗能量。积分值对照加窗时域均方，相对误差须小于 1e−9。瀑布横向每 4 个频点平均，纵向按时间顺序聚合到 256 行。
2. 对未扣噪的线性功率累积，取首次达到 0.5% 和 99.5% 的两端频点，含端点计数乘频率步长。它描述当前采样窗口内的功率分布。不能据此估计发射机的法规占用带宽、绝对增益或噪声系数。
3. 每 262144 点独立寻找最强频点，末窗不足时按实际长度加窗再补零，少于 4096 点的尾段只从选峰中排除并记录。频率步长分别为约 191 Hz、954 Hz。峰可来自噪声、本振泄漏或不同信号。缺少已校准的载波和卫星身份时 doppler_Hz 保持 null，不拟合速度。
4. 理想接收机将录波复包络乘上 exp(j·2π·Δf·t)，Δf 为录波中心减项目本振和 1975 MHz。核对能量、相对相位步进。按原始谱频点中心加 Δf 计算理想矩形 ±120 MHz 窗内的观测功率比例。未模拟非线性、相噪、混叠抑制或实物滤波器。
5. 在独立仿真支路逐窗循环注入 −62.5、0、+62.5 kHz，每窗相位重置。计算仿真与原样本共轭的乘积，对相邻乘积做差分相位的加权复数累加，取辐角乘采样率除以 2π，再减 Δf。要求无相位绕回且有相邻非零样本，无参考窗口单独计数，误差阈值 0.01 Hz 仅适用于数值测试。

## 回归测试

常规验证使用临时合成单音（fixture.cf32 和 fixture.ci16，50 MS/s，CH4 中点加 12.5 kHz），不需要下载录波。检查正负频率、功率归一、窗泄漏、宽度、注入频移、文件破损与重复编号。真实录波用独立 NumPy FFT 复核全部 PSD 频点、分位宽度和逐窗候选峰值，并验证输出哈希与注入误差。数学模型边界见 [验证索引](verification.md)。MCP 的 lnb_iq 只返回结果，不写文件。

## 1204-17-18.wav 用户录波

`data/raw/1204-17-18.wav` 保持只读且不随 Git 分发。RIFF/WAVE PCM16 小端，双声道 640000 帧/秒，215173152 帧，336.20805 秒。数据块 860692608 字节，末尾 LIST 元数据不进入分析。完整文件 SHA-256 为 `51f7d7b6e7b48ebeddf8ed82548bcda31ee8fa35925813c40a1611e64f6e3f53`。仅接受该指纹和布局。当前未确认调谐频率、通道映射、标定和信号身份。录波内的字符串不参与调谐。

```powershell
cargo run --release --locked --features iq --bin iq -- wav v1wav01
python tests/check_wav.py v1wav01
```

已有结果使用新运行名。输出位于 `data/derived/iq-wav-v1wav01/`，查看 report.html、manifest.json、psd.csv、offset.csv、simulation.csv 和 waterfall.png。只读 MCP 调用 `lnb_wav`，参数 `{"recording":1}`。在假设左声道 + j 右声道下分块计算双边谱，交换两个声道会反转频率轴。4096 点周期 Hann 窗，无重叠，52532 个完整窗，尾样本只计入时域和全记录仿真。offset.csv 每行是一个时间段的最强平均谱线，第三列为 FFT 间隔，不能当作多普勒或频率测量精度。

- 最高平均谱线 +98.75 kHz。按 |f| < 120 kHz 求和约占总谱功率的 95.10%。左通道有两次触及编码端点，右通道为零。单凭端点计数不能确认过载。
- 以原记录功率为 1，理想离散频移 +62.5 kHz 后为 1，分别注入原复数 RMS 10% 的 +62.5 kHz 单音、10% 共轭镜像后约为 1.00997622、1.01005919。仿真用原始信号和人工项的内积展开，Python 按样本直接合成复核。均未替换原始数据。
- 0.64 MHz 数字频宽不能验证 240 MHz 整信道，也没有证据将该文件绑定 CH4 或 CH6。此文件用于窄带相对基带检查，与两项 RF 模型回放分开。
