# Wingie2

![Wingie2 Front](https://user-images.githubusercontent.com/4593629/158756306-aa6c1218-f6ec-44c0-8c54-b04b49531801.jpg)

小羽二代是一个手持立体声共鸣器，自带麦克风，可以即时与人声和周围的环境产生关系，也可以连接其他设备，或作为开发平台使用。

Wingie2 is a handheld stereo resonator with a built-in microphone. Play it with your voice and surroundings, connect external audio or MIDI gear, or use it as an open development platform.

- **在线工具与手册 / Web Tools & Manual**: [mengqimusic.github.io/Wingie2](https://mengqimusic.github.io/Wingie2/)（[图文手册 / Manual](https://mengqimusic.github.io/Wingie2/manual/) · USB 网页配置 / Configuration · 固件安装 / Firmware Installer）
- **仓库文档 / Docs**: [`MPE.md`](MPE.md) · [`ALT_TUNING.md`](ALT_TUNING.md) · 手册源码 / Manual Source: [`MANUAL.zh.md`](MANUAL.zh.md) / [`MANUAL.en.md`](MANUAL.en.md)
- **固件下载 / Releases**: [GitHub Releases](https://github.com/mengqimusic/Wingie2/releases)
- **自行编译 / Build Firmware**: [中文环境配置](#中文) · [English Setup](#english)

## 使用与配置

### 网页配置与固件安装

打开 [Wingie2 在线工具页](https://mengqimusic.github.io/Wingie2/)，用桌面版 Chrome 或 Edge 通过数据线连接小羽，即可在浏览器里升级固件或调整设置。连接前请关闭 Arduino Serial Monitor、DAW 或其他占用串口的软件。

- **固件安装**：选好要安装的版本，连接小羽的 USB 串口后点击安装。常规升级会保留已保存的 MIDI 通道、律制、山洞与比例设置。
- **USB 网页配置**（需 v4.10、v4.20、v4.30 及之后正式版固件）：连接后可直接调整左右声道模式与输入阈值、A3 基准音高、调律（标准与 8 种替代律制）、前/后级增益、三个 MIDI 通道路由、MPE 开关、线路输入立体声/单声道、比例设定，以及左右各 3 组山洞频率与静音。每次修改立刻作用于当前声音；确认后点击 **保存到闪存**，重启后才会保留。面板上的混合、衰减和音量推杆只控制当前演奏，不写入闪存。

### MPE 模式

MPE 开关在 USB 网页配置里，出厂默认关闭，保存后随闪存保留。

- **关闭**：通道 1–16 按常规左 / 右 / 共用通道工作（出厂默认 1 / 2 / 3），通道 13 调律、14 / 15 山洞频率和 16 全局设置 CC 均可用。
- **开启**：启用标准 Lower Zone（Manager 为通道 1，Member 为通道 2–16），音符按到达顺序左右声道交替分配（处于山洞模式的一侧自动跳过）。通道 1 的弯音与 CC 全局生效，通道 2–16 的弯音逐音生效；弯音范围默认 Manager ±2 半音、Member ±48 半音，可用 RPN 0 调整。此时常规路由与通道 13–16 控制 CC 由 MPE 接管，山洞和全局设置改用网页配置调整。
- **压力表情**：触后（Channel Pressure）与 CC 74 共同拉长衰减时间，按得越重尾音越长。MPE 复音与比例模式每音最多加 2 秒（单侧最多 6 秒）；琴弦、音块及非 MPE 路由通道整侧最多加 6 秒。

完整操作与 MIDI 说明见 [在线图文手册](https://mengqimusic.github.io/Wingie2/manual/)、[`MPE.md`](MPE.md) 与 [`ALT_TUNING.md`](ALT_TUNING.md)。

## Usage & Web Tools

### Web Configuration & Firmware Update

Open [Wingie2 Web Tools](https://mengqimusic.github.io/Wingie2/) in desktop Chrome or Edge and connect Wingie2 with a data-capable USB cable. Close Arduino Serial Monitor, DAWs, or any other software using Wingie2's serial port before connecting.

- **Firmware Installer**: Pick a release, connect Wingie2's USB port, and install or upgrade firmware in the browser. Standard updates preserve your saved MIDI channels, tuning, Caves, and Ratio settings.
- **USB Configuration** (requires official firmware v4.10, v4.20, v4.30, or later): Adjust left/right Mode and Input Threshold, A3 tuning reference, Tuning (Standard plus 8 alternate tunings), Pre/Post Clip Gain, MIDI channel routing, the MPE switch, stereo/mono line input, the shared Ratio profile, and all three Cave banks per side (frequency and mute). Valid edits change the running sound immediately; click **Save to Flash** to keep them across restarts. Mix, Decay, and Volume remain live physical faders and are not written to flash.

### MPE

MPE is controlled by a switch in USB Configuration (factory default off, persisted in flash).

- **Off**: Channels 1–16 use conventional Left / Right / Both routing (factory defaults 1 / 2 / 3), and the Channel 13 tuning, Channel 14/15 Cave-frequency, and Channel 16 global-setting CCs remain active.
- **On**: Wingie2 runs as a single Lower Zone (Manager on Channel 1, Members on Channels 2–16). Incoming notes alternate between the left and right channels (skipping any side in Cave mode). Channel 1 Pitch Bend and CCs apply globally, while Member Pitch Bend acts per note (default bend ranges ±2 / ±48 semitones, adjustable via RPN 0). Conventional routing and Channel 13–16 control CCs are taken over by MPE; adjust Caves and global settings via USB Configuration.
- **Pressure Expression**: Channel Pressure and CC 74 combine to lengthen decay time—the harder you press, the longer the tail. In MPE Poly and Ratio modes, each note adds up to 2 s (up to 6 s per side); in String, Bar, and non-MPE routed channels, pressure adds up to 6 s for the side.

For full instructions and MIDI details, see the [Online Manual](https://mengqimusic.github.io/Wingie2/manual/), [`MPE.md`](MPE.md), and [`ALT_TUNING.md`](ALT_TUNING.md).

## 编译过程 Compiling

网页配置源码位于 [`Tools/wingie_config.html`](Tools/wingie_config.html)，网页刷机源码位于 [`Tools/wingie_flasher.html`](Tools/wingie_flasher.html)，发布打包说明见 [`Tools/firmware_release/README.md`](Tools/firmware_release/README.md)。

Web tool sources live in [`Tools/wingie_config.html`](Tools/wingie_config.html) and [`Tools/wingie_flasher.html`](Tools/wingie_flasher.html); release packaging instructions are in [`Tools/firmware_release/README.md`](Tools/firmware_release/README.md).

安装 [Faust](https://faustide.grame.fr/)  并将路径加入 PATH（osx）Install [Faust](https://faustide.grame.fr/)  and add it to PATH (osx) 

在编写完 .dsp 文件之后，使用 `faust2esp32 -ac101 -lib <Your File Name>.dsp` 命令编译 Faust .dsp 文件，解压所生成的 zip 文件，并将内容移至你的 Arduino 代码文件夹下。可以通过建立批处理文档将此过程自动化，以节省时间。下面的例子是 OSX 上的做法。

To compile Faust .dsp file, use the command `faust2esp32 -ac101 -lib <Your File Name>.dsp` then unzip the generated file and put them into your Arduino sketch folder. You can also automate this process by creating a batch processing file. Following is an example for OSX.


```
#!/bin/bash
cd "$(dirname "$BASH_SOURCE")" || {
    echo Error getting script directory >&2
    exit 1
}

faust2esp32 -ac101 -lib <Your File Name>.dsp

unzip -o <Your File Name>.zip

mv -f ./<Your File Name>/*.* ./<Your Arduino Sketch Folder>
```

在 Windows 上，可创建相同功能的 .bat 文件。

A .bat file of identical functions can be created for Windows.

## 如何建立编程环境 How to build programming environment

### 中文

1. 下载 Arduino https://www.arduino.cc/en/software

2. 打开下列菜单，在“附加开发版管理器网址“中填入下面的链接 https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json

![c1](https://user-images.githubusercontent.com/4593629/158773019-20344ef1-9385-4675-83df-5215cc4624f3.jpg)
![c2](https://user-images.githubusercontent.com/4593629/158773026-535a0e4e-a833-4929-b494-8c8754f4ec60.jpg)

3. 在 Arduino 软件中，打开菜单 工具-开发版-开发板管理器，搜索 ESP32 并安装 **2.0.4** 版本（2.0.5 与 3.x 核心不兼容）。安装完毕之后选择 ESP32 Dev Module

![c3](https://user-images.githubusercontent.com/4593629/158773034-031a8ea6-4bb5-45df-b1db-b1e0d5831ea9.jpg)
![c4](https://user-images.githubusercontent.com/4593629/158773127-2696f499-18b2-4192-ad1d-3f975e0981c3.jpg)

4. 将 “Libraries” 中的内容放到 文稿/Arduino/Libraries 下面

5. 打开 Arduino 软件，点击菜单 项目->加载库->库管理器。搜索并安装 Francois Best 的 MIDI Library 和 Adafruit AW9523 库

![c5](https://user-images.githubusercontent.com/4593629/158773259-5106c61e-e7c4-4058-86ce-c3d557acafad.jpg)
![c6](https://user-images.githubusercontent.com/4593629/158773832-44c7d6b6-0509-4fd3-877c-ded94093ca39.jpg)

6. 打开 Wingie2.ino。选择端口（cu.usbserial-xxxxx 或者 cu.SLAB_USBtoUART）。点击菜单 工具->Upload Speed 改成 460800，点击上传

### English

1. Download Arduino https://www.arduino.cc/en/software

2. Open the preferences and paste this web address in "Addtional Boards Manager URLs" https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json

![c1](https://user-images.githubusercontent.com/4593629/158773019-20344ef1-9385-4675-83df-5215cc4624f3.jpg)
![c2](https://user-images.githubusercontent.com/4593629/158773026-535a0e4e-a833-4929-b494-8c8754f4ec60.jpg)

3. In Arduino software, open the menu Tools-Development Board-Board Manager, search for ESP32 and install (use version 2.0.4 -- this project does not work properly yet with version 2.0.5)

![c3](https://user-images.githubusercontent.com/4593629/158773034-031a8ea6-4bb5-45df-b1db-b1e0d5831ea9.jpg)
![c4](https://user-images.githubusercontent.com/4593629/158773127-2696f499-18b2-4192-ad1d-3f975e0981c3.jpg)

4. Copy the files in the "Libraries" directory of the project to Documents/Arduino/Libraries

5. Open Arduino software, click menu Sketch->Include Library->Manage Libraries. Install MIDI Library by Francois Best and Adafruit AW9523 Library

![c5](https://user-images.githubusercontent.com/4593629/158773259-5106c61e-e7c4-4058-86ce-c3d557acafad.jpg)
![c6](https://user-images.githubusercontent.com/4593629/158773832-44c7d6b6-0509-4fd3-877c-ded94093ca39.jpg)

6. Open Wingie2.ino. Choose port (on macOS, it should be named cu.usbserial-xxxxx or cu.SLAB_USBtoUART; on Windows, it will probably be named COMxxx). Click menu Tools->Upload Speed, change it to 460800, hit upload

---

http://mengqimusic.com

Including a part of the I2C Device Library http://i2cdevlib.com/
