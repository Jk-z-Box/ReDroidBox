# 组件与构建

安装器从上游和本项目的 GitHub Release 获取文件，在目标 Debian 主机本地构建镜像。下载链接、发布版本、文件哈希、镜像清单摘要与 amd64 镜像 ID 见 [lib/build.py](../lib/build.py)。Debian 系统软件包由 apt 管理。第三方组件的版权和使用条件由各自权利人决定。

| 项目 | 用途 |
|---|---|
| [ReDroid](https://github.com/remote-android/redroid-doc) | Android 13 x86_64 基础镜像 |
| [MindTheGappsBuilder](https://github.com/s1204IT/MindTheGappsBuilder) | 可选 Google 组件，13.0.0 x86_64，20240226 |
| [Magisk for ReDroid](https://github.com/ayasa520/Magisk) | 可选 Magisk v31.1 |
| [redroid-script](https://github.com/ayasa520/redroid-script) | Magisk 引导脚本参考来源。`android/bootanim.rc` 含修改，保留[原许可](../android/Magisk-integration.LICENSE) |
| [Farm](https://github.com/liuzhuogood/Farm) | v2026.12.4，浏览器控制，运行于独立 Debian 容器 |
| [Caddy](https://github.com/caddyserver/caddy) | HTTPS、站点认证、反向代理 |
| [VerySync](https://www.verysync.com/) | v2.33.2，独立系统用户和状态目录 |
| [MiXplorer](https://mixplorer.com/) | 默认安装 6.68.4 通用版，构建号 24112320，包名 `com.mixplorer`，由 Hootan Parsa 签名。可[核对 SHA-256](https://www.apkmirror.com/apk/hootan-parsa/mixplorer/mixplorer-6-68-4-release/mixplorer-6-68-4-apk-download/) |
| [nexus.xml](../android/nexus.xml) | 默认写入系统 sysconfig，来自 USGP v0.3，包含设备特性和电源管理配置 |
| [LocalSend](https://github.com/localsend/localsend) | v1.19.0 Android x64，新装默认启用，旧版升级可手动启用 |
| [scrcpy](https://github.com/Genymobile/scrcpy) | 电脑端客户端，由用户在自己的电脑上安装 |

MiXplorer 原始 APK 由 [v1.0.2 发布附件](https://github.com/Jk-z-Box/ReDroidBox/releases/download/v1.0.2/MiXplorer-6.68.4.apk) 提供，安装前校验 SHA-256 和 APK 签名。第三方 APK 和 XML 不适用本项目的 MIT 许可。

使用 Google 服务须遵守相应条款，无法保证具体设备能通过认证或所有应用均兼容。若无权使用某个可选组件，请在自定义安装中关闭。项目不提供预装第三方组件的镜像下载。

## 重建媒体扫描器

使用 JDK、Android SDK 33 的 `android.jar` 和 R8 的 D8 工具。代码以 Java 8 为目标编译。安装器使用仓库中的小型 DEX，运行时通过私有管道与 Android 通信。

```bash
ANDROID_JAR=/opt/sdk/platforms/android-33/android.jar R8_JAR=/opt/tools/r8.jar bash media-index/compile.sh
```

工具链版本可能影响 DEX 的二进制输出。如修改源码，检查工作区后在 Linux 上重新生成清单并运行测试。

```bash
git ls-files -z -- ':!SHA256SUMS' | xargs -0 sha256sum > SHA256SUMS
bash ci/check.sh
```
