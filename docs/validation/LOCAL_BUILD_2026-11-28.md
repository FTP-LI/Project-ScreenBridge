# 屏桥本地构建验证

2026-11-28，Windows x64。构建和测试均在电脑本地完成，平板由另一项任务使用。

| 组件 | 构建或验证入口 | 结果 |
| --- | --- | --- |
| 正式鸿蒙应用 | 在仓库根目录运行 `powershell -NoProfile -ExecutionPolicy Bypass -File apps/harmony/screenbridge/Build-Harmony.ps1` | DevEco内置工具生成61,284字节的未签名HAP，ZIP校验通过，包含ets/modules.abc |
| Windows间接显示驱动与宿主 | 在x64开发环境中，从产物目录调用仓库内的 `drivers/windows/display/Build-Display.cmd` | 生成AMD64的ScreenBridgeIdd.dll和ScreenBridgeIddHost.exe |
| 帧桥与帧槽 | MSVC编译frame_bridge_monitor.cpp、frame_bridge_test.cpp与frame_slot_test.cpp；帧桥测试定义SCREENBRIDGE_TESTING并链接advapi32.lib | 监视器生成成功，两项原生测试程序均退出0 |
| Python助手、视频发送器与USB协议 | 分别以tests/windows/helper、tests/windows/streaming、tests/windows/usb、prototypes/usb/host为目录运行python -m unittest discover -s | 分别通过56、10、2、23项测试 |
| 鸿蒙协议 | DevEco内置Node运行--test prototypes/usb/harmony/test-protocol.mjs tests/harmony/screenbridge_control_test.mjs | 8项通过 |

本机从微软Visual Studio发行清单获取MSVC工具，目录版本14.44.35207；使用微软NuGet包Microsoft.Windows.SDK.CPP、Microsoft.Windows.SDK.CPP.x64和Microsoft.Windows.WDK.x64，三个包的版本均为10.0.26100.6584。工具和构建中间文件位于忽略目录work/local-build。该机复现原生构建可在仓库根目录运行 `python work/local-build/compile.py`；该脚本依赖本机已解包的工具。使用已安装工具链的机器可直接使用仓库的Build-Display.cmd及tests/windows/display/README.md中的帧桥命令。

显示驱动、USB配件接口和USB正常模式启动接口分别组包。三份INF均通过InfVerif的/w与/h检查；Inf2Cat以10_GE_X64为目标生成三个未签名目录文件，无错误和警告。原生产物位于work/local-build/out，驱动包位于work/local-build/packages。驱动安装加载、平板部署与端到端画面留待真机时段验证。

## Windows硬件编码与协议回读

参考电脑使用NVIDIA GeForce RTX 3080 Laptop GPU。Python 3.12虚拟环境安装PyAV 16.1.0后，以h264_nvenc编码带行填充的1920×1080合成BGRA画面，帧率参数为30。首帧包含固定随机纹理以触发跨包分片，其余画面明暗交替以校验解码顺序。

本轮将60个访问单元经VideoSender封装，在内存传输上读回75个SBP1帧，协议数据共959121字节。重组后本机H.264解码器输出60张1920×1080图像，关键帧序号为0和30。检查覆盖每帧时间戳、明暗顺序、停止消息和末尾缓冲。该项衡量主机编解码与协议互操作。USB传输、平板显示帧率和延迟另行实测。

从仓库根目录复现：

```powershell
python -m venv work/video-venv
& work/video-venv/Scripts/python.exe -m pip install --only-binary=:all: av==16.1.0
& work/video-venv/Scripts/python.exe tests/windows/streaming/validate_h264.py --output work/screenbridge-reference.h264
```

本次留存码流为work/local-build/out/screenbridge-reference-1080p30.h264，SHA-256为5EAA9815F5470C184BA4D2E39BA36302709EB677113635882E26B62730DC3EF1。

## 鸿蒙原生解码组件构建

正式平板应用接入DevEco内置SDK的OH_VideoDecoder和XComponent显示面。解码器启动后发送SBC1就绪消息，USB接收循环把SBV1重组后的H.264访问单元、时间戳和关键帧标志提交给解码器，输出回调将解码结果交给Surface。样机配置为1920×1080，原生输入上限为2MiB。

本机重新运行正式应用构建脚本，生成1,420,042字节的未签名HAP，SHA-256为9fbb03a5ce34c4022bfb52295229881866bc22eae9ecddbaf58a3e86bed28890。包内ZIP校验通过；包含ArkTS字节码、ARM64解码组件及C++运行库。解码组件引用OH_VideoDecoder_PushInputBuffer和OH_VideoDecoder_RenderOutputBuffer。两组Node协议测试合计8项通过。平板安装、解码器运行时启动、首帧可见和持续显示帧率留待设备空闲后实测。

## 帧桥至编码器

Windows构建脚本同时生成ScreenBridgeFrameReader.dll。读取端沿用FrameBridge的序列号与CRC校验，按帧桥事件等待新画面，将BGRA行距、像素和主机单调时钟时间戳交给编码器。send_display使用同一VideoSender封装编码结果，并在停止时释放读句柄。

独立测试进程在临时Local命名空间发布两张1920×1080画面。接收端经原生共享内存读取、NVIDIA H.264编码、内存传输、协议重组和本机解码，读出两帧，首像素亮度依次为42、196，时间戳递增，停止消息的访问单元编号为2。该测试验证跨进程数据路径，实际IDD发布、WinUSB发送和平板显示需在设备空闲后联合验收。

复现时在配置好的x64开发环境中构建读取器和测试发布器，然后运行Python验证。下面的命令从工程根目录执行，产物目录须已存在：

```powershell
Push-Location work/local-build/out
& ../../../drivers/windows/display/Build-Display.cmd
cl /nologo /std:c++17 /EHsc /MD /O2 /I../../../apps/windows/streaming /Fe:frame_stream_publisher.exe ../../../tests/windows/display/frame_stream_publisher.cpp ../../../apps/windows/streaming/frame_bridge.cpp advapi32.lib
Pop-Location
& work/video-venv/Scripts/python.exe tests/windows/streaming/validate_display_stream.py work/local-build/out
```

## WinUSB并发停止回归

原生后端统一管理bulk读、bulk写和控制传输的异步请求。关闭会话时停止接收新请求并取消在途操作，最后一个操作完成后释放接口和文件句柄。单个请求超时时保留事件、缓冲区和OVERLAPPED结构，直到系统返回最终完成状态。超时与成功完成同时发生时，调用方仍能收到已完成的数据。

运行 `python -m unittest discover -s tests/windows/helper`，59项通过。新增3项使用模拟WinUSB和系统完成回调，分别覆盖并发读写期间重复关闭、控制传输超时后延迟完成、成功读取与超时取消竞争。真实设备的取消耗时和拔线后重连仍待测量。

## Windows助手的视频会话入口

开发助手使用已配对设备的SBC1就绪消息启动独立视频线程，同一WinUSB接口负责接收控制消息和发送视频。视频线程托管屏桥显示宿主及帧桥读取器，将首个关键帧完整写出后记录发送状态。平板主动停止时先释放旧视频线程，再接受新的就绪消息；设备移除时按接口所属设备取消操作。宿主的标准输入管道随父进程退出而关闭，用于结束本次显示设备的生命周期。

本机重建ScreenBridgeIddHost.exe与ScreenBridgeFrameReader.dll。助手61项测试通过，其中模拟传输验证重复就绪消息、停止后重新启动、移除当前设备及编码失败清理。另以独立Local帧桥发布进程再次通过两帧1920×1080编解码回读。尚待在实机上确认宿主权限、真实扩展拓扑和画面送达。待机阶段按需导入编码依赖，资源占用尚待测量。

就绪设备的开发联调入口为 `work/video-venv/Scripts/python.exe apps/windows/helper/main.py --components-dir work/local-build/out`。该命令会监听真实设备，须在已安排的真机时段运行。本次仅执行入口的--help检查及离线回归。

## 平板端帧数与首帧计时

应用现分别计数成功送入解码器的访问单元和成功交给Surface的输出缓冲区。Surface提交帧率取相邻两次采样的输出计数差除以平板单调时钟的实际间隔；界面约每秒刷新一次，停止时保留最终累计值。首帧时间从首次调用解码器提交输入前开始，到首次成功向Surface提交输出后结束，均使用平板进程内的单调时钟。该值覆盖首个解码输出的等待时间，USB传输、主机采集和屏幕扫描显示分别验收。

本机通过DevEco内置SDK重新构建未签名HAP（1,427,705字节，SHA-256为d50fd8972ce518aac1ffa917520b0c245e0b9303f69d03f3ba5c77a35f65cb32）。ZIP校验通过，ARM64组件包含两个统计字段和Surface输出符号，协议回归8项通过。设备端测量值待真机运行后填写。1080p30验收时使用连续变化且逐帧可辨的画面，分别记录Surface提交速率与平板实际可见的不同帧数；可用高速摄影记录带帧编号的测试画面并按拍摄时间统计，注明采样时长与摄影帧率。

## 1080p帧桥耗时

本机同进程分别创建生产者和消费者，在独立Local共享内存中串行发布并读取1920×1080、每像素4字节的画面。每次计时从Publish前开始，到Latest返回后结束，包含两次CRC32计算和两端复制；随后逐字节校验像素。相同MSVC工具链及/O2设置，预热5帧后各采样30帧，中位数取中间两值均值，P95取排序后第29项。

| 帧桥校验实现 | 中位耗时（ms） | P95耗时（ms） |
| --- | ---: | ---: |
| 原逐位IEEE CRC32 | 125.059 | 126.239 |
| 八字节查表IEEE CRC32 | 9.066 | 9.912 |

共享头的CRC32保持IEEE格式，原生回归直接核对123456789的共享头校验值0xCBF43926，并覆盖损坏帧拒收。发布端在更新共享段前计算CRC，读取端取得稳定快照后验证。驱动将每行有效像素打包为BGRA，跳过GPU行填充，运行时保留错误日志。显示驱动和帧桥读取器已重新编译，驱动目录文件已更新；两帧跨进程编解码测试再次通过。本项计时仅覆盖CPU帧桥。GPU读回、编码传输及实际平板呈现的联合时间待测。

在配置好的x64开发环境中，使用/O2编译tests/windows/display/frame_bridge_timing.cpp与apps/windows/streaming/frame_bridge.cpp，包含路径为apps/windows/streaming，链接advapi32.lib，执行生成的frame_bridge_timing.exe即可复测。

## Windows首次配对入口

开发助手支持在首次运行时向原启动命令追加 `--pair`。在单台参考平板已连接的条件下，助手识别正常模式或配件模式；正常模式先握手，再等待配件接口就绪。用户确认后重新核对同一配件实例，将其本机标识写入当前用户的配对文件，并开始监听。后续启动使用原命令，无需追加参数。正常模式与配件模式的WinUSB打开操作均按所选实例枚举接口。跨端口后该标识能否保留仍需真机验证。

本轮仅在临时目录和模拟设备上运行。助手65项测试通过，覆盖正常模式切换、配件延迟就绪、取消配对、多设备歧义、确认期间更换设备、配对文件重新载入、相同VID/PID的实例区分，以及多个存储实例更新和写入失败后的重试。未修改真实配对文件或平板状态。

## Windows冷启动与插拔通知顺序

助手订阅PnP后先获取设备快照。枚举或分发快照期间收到的通知按到达顺序排在快照之后，同一实例的相同状态只分发一次。接口从未就绪变为就绪时重新评估配对；快照读取期间已移除的实例跳过，继续查询其他候选设备。启动失败会撤销订阅，重启后已撤销订阅的迟到回调被忽略。

本机运行 `python -m unittest discover -s tests/windows/helper`，69项通过。本轮新增覆盖回放快照期间移除尚未分发的设备、枚举失败后重试、接口延迟启动和状态查询时设备消失。真机验证仍分别记录先插线后启动助手、助手已启动后插线两个场景的实际结果。
## 前台等待与重连

平板应用仅在前台且显示组件可用时监听USB配件的连接与断开事件。注册完成后立即枚举已有配件；同一配件的重复通知不重复打开，拔线后等待下一次连接，用户主动停止时取消订阅。这里的离线结论来自代码编译和状态转换测试，实际设备的事件交付仍待验证。

## Windows x64开发包

从空目录重新编译显示驱动、宿主和帧桥读取器，随后组装Windows开发包。可在本机已有的微软工具缓存下复现：

```powershell
python scripts/windows/Build-Windows.py --inputs work/windows-package-inputs/verified --tool-cache work/local-build --output work/screenbridge-package-new
```

输入目录包含Python官方的python-3.12.10-embed-amd64.zip，以及PyPI发布的av-16.1.0-cp312-cp312-win_amd64.whl、pyusb-1.3.1-py3-none-any.whl。构建脚本校验三个输入的SHA-256。已配置项目指定MSVC及WDK的开发命令行可以省略--tool-cache。输出目录包含嵌入式Python、编码和USB依赖、助手源码、显示宿主、帧桥读取器、三个经InfVerif和Inf2Cat检查的未签名驱动包及项目许可证。参考机的常规USB路径使用WinUSB；旧调试身份实验另需libusb后端。

从工程外的临时工作目录调用开发包入口的--help。再用包内解释器、帧桥DLL、GPU编码器和协议模块完成1920×1080的两帧本地回读，解码首像素亮度依次为26、220。压缩归档为work/ScreenBridge-Windows-x64-development.zip，43,146,486字节，SHA-256为9c7be686e7b16e0b3fd37d4de9de092b902f5ce8b461e5ed1885c461859a950b，ZIP校验通过。此次使用当前开发机的显卡驱动和系统运行库；新机部署、驱动签名安装及真机USB传输另行验收。

## Windows驱动送签材料

在现有离线构建命令末尾增加`--with-driver-submission`，构建程序将同时生成`submission/ScreenBridge-x64.cab`。输入目录还需包含14.44.35211.0版微软x64 Visual C++运行库。此选项从同一次编译生成优化后的显示驱动、PDB和目录文件。独立解包核对8个成员，并验证PDB的GUID与age和显示驱动内的CodeView记录一致。现有开发安装包的三个INF和显示驱动DLL另用SignTool分别核对了开发签名目录中的文件摘要。开发安装包与此次含符号的送签构建属于不同产物。

此CAB待发布者签名。微软为证明签名测试流程要求硬件开发者计划账号和EV代码签名证书。通过该流程也不会自动获得面向零售用户的Windows Update分发。正式分发需按所选发布渠道完成签名，并验证微软返回的驱动包能在默认安全设置的目标电脑安装、配对和显示。[送签包校验数据](results/2026-11-29-driver-submission.json) · [微软驱动签名流程](https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/code-signing-attestation)
