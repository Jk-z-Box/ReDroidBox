# ReDroidBox

在无桌面的 Debian 13 上部署 Android 13。可以用浏览器或桌面端 scrcpy 操作 Android，用微力同步把照片和视频写入共享目录。安装后输入 `rbox` 打开中文管理菜单。

[English](README_EN.md) · [管理手册](docs/guide.md) · [安全说明](SECURITY.md) · [发布记录](CHANGELOG.md)

## 一键安装

使用一台独立的 **Debian 13 amd64** 主机或虚拟机。需要 systemd、支持 `binder_linux` 的内核、可用的 IPv4 默认路由，以及支持 POSIX ACL 的本地存储。建议 4 核、4 GB 内存、20 GB 以上可用空间，为相册和备份另留空间。先校准时钟并固定 DHCP 租约。

> 完整安装会启用 Docker、加载内核模块、创建特权 Android 容器，并将宿主的 `kernel.pid_max` 调为 65536。该设置影响整台主机，可在自定义安装中关闭。请先阅读[安全说明](SECURITY.md)。已有独立 ReDroid 或微力同步的主机请先规划迁移。

使用 root 在交互式 Bash 终端执行。精简系统缺少 curl 时，先运行 `apt-get update && apt-get install -y curl ca-certificates`。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Jk-z-Box/ReDroidBox/v1.3.0/install.sh)
```

1. 选择 **1 完整安装** 或 **2 自定义安装**。核对识别出的主机 IP 和网段。
2. 设置网页控制和微力同步的用户名、密码。密码输入时不回显，支持 10–72 字节，建议使用不同密码。
3. 确认安装。脚本按需安装依赖，下载并校验第三方组件，构建本地镜像，配置系统服务并执行健康检查。
4. 运行 `rbox info` 查看本机地址。首次使用浏览器时先核对证书。打开微力同步后，自行添加同步任务并指定本机目录。

重复运行安装命令会识别已有 ReDroidBox。程序不会自动接管旧部署或迁移个人文件。需要先审查源码时可从 [v1.3.0](https://github.com/Jk-z-Box/ReDroidBox/releases/tag/v1.3.0) 下载源码包，在解压目录下执行 `sha256sum -c SHA256SUMS` 和 `bash install.sh`。

## 接管已有的 rdctl 部署

如果当前机器使用 `/opt/redroid/rdctl`、原三容器 Compose、独立微力同步、redroid-lan 和 Shared 媒体索引，可以单独安装管理菜单。先在 Debian 上以 root 运行只读检查。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Jk-z-Box/ReDroidBox/v1.3.0/install.sh) --adopt --check
```

检查通过后，去掉最后的 `--check`，按提示确认。安装器备份配置，保留原容器、应用数据、账号、DHCP、MAC、ACL、证书和开机策略。普通安装命令不会自动接管。

`rbox` 打开兼容菜单。运行 `rbox help` 查看可用命令，`rbox doctor` 核对健康。接管模式中的 `rbox update` 只更新兼容管理程序，`rbox detach` 只撤销管理入口。原 `rdctl` 仍然可用。使用前请阅读[支持的布局、备份范围和功能区别](docs/guide.md#接管模式)。

## 连接方式

| 服务 | 默认入口 | 访问方式 |
|---|---|---|
| 网页控制 | `https://主机IP:8443/` | Farm + Caddy，局域网 HTTPS，安装时设置的 Web 账号 |
| 微力同步 | `https://主机IP:8886/` | 独立 HTTPS 管理页面，使用微力同步账号 |
| 远程 scrcpy | `主机IP:5555` | 客户端直接连接 ADB，默认局域网并启用 RSA |
| LocalSend | `主机IP:6680` 或独立 IP | 发送端和接收端使用相同端口，UDP 发现、TCP 传输 |
| 本机管理 | `rbox` | 在 Debian 终端运行，需 root 权限 |

网页与外部 ADB 使用独立连接。`rbox adb off` 可以关闭外部端口，网页投屏仍可使用。要允许所有 IPv4 来源连接指定的主机地址，可运行 `rbox adb access all` 并确认，建议保留 RSA。请勿在路由器上把 ADB 转发到公网。

```bash
rbox                        # 中文菜单
rbox status                 # 容器和服务状态
rbox doctor                 # 健康检查
rbox web user               # 修改网页用户名
rbox web password           # 修改网页密码
rbox sync password          # 修改微力同步密码
rbox adb                    # 端口、范围、授权、连接管理
rbox storage test           # 验证微力同步账户与 Android 的读写权限
rbox media check            # 对照共享文件和 Android 媒体库
rbox help                   # 快捷指令列表
```

## 局域网与远程管理

交互安装提供 Bridge、Macvlan DHCP 和 Macvlan 静态地址三种模式，预选 DHCP。无人值守安装未指定地址时保留 Bridge。独立网卡仅用于可信局域网，虚拟交换机需允许多个 MAC 地址。主机上的网页、微力同步和 ADB 入口继续可用。

DHCP 模式首次生成并保存固定 MAC，地址由 DHCP 服务器决定。需要长期固定 IP 时，请把 `rbox network status` 显示的 MAC 和所需地址绑定在实际 DHCP 服务器上。旧版升级保留原网络模式。LocalSend 默认安装，**需要手动打开**，关闭时不要求端口在线。详见[网络操作和故障回退](docs/guide.md#局域网与远程管理)。

```bash
rbox network status         # 配置和实际模式
rbox network switch dhcp    # 启用 DHCP 独立地址
rbox network renew          # 立即请求续租
rbox network mac            # 设置固定 MAC
rbox network hostname       # 设置 DHCP 主机名
rbox network test           # 检查网卡、租约和正在运行的 LocalSend
rbox network rollback       # 回到 Bridge
rbox localsend enable 6680  # 旧版升级后启用 LocalSend 管理
rbox localsend port 6680    # 修改端口
rbox sync remote            # 检测回环和 LAN 管理入口
rbox cert renew             # 手动续签微力同步 HTTPS 证书
```

网页控制支持 HTTP/3 和 TCP。微力同步外部继续使用 HTTPS，原生管理服务仅监听本机回环。升级后请核对新的微力同步证书。旧版升级不会自动增加 LocalSend 监听端口。

## 默认共享目录

| Debian | Android | Android 权限 | 本项目自动扫描 |
|---|---|---|---|
| `/mnt/data/Shared` | `/sdcard/Shared` | 读写 | 照片和视频，递归 |
| `/mnt/data/VerySync` | `/sdcard/VerySync` | 读写 | 关闭 |
| `/mnt/data/Download` | `/sdcard/Download` | 读写 | 关闭 |
| `/mnt/data/Debian` | `/sdcard/Debian` | 只读 | 关闭 |

同一份文件通过绑定挂载直接共享。微力同步使用独立的 `rboxsync` 账户，默认对以上四个目录有读写权限。Android 应用仍需取得相应的存储权限。`DCIM` 未映射，`rbox backup full` **不包含宿主共享文件**。

`/sdcard/Shared` 下新增的目录会自动纳入监听。默认等写入稳定约 2 秒，每批最多处理 100 个文件，每 15 分钟核对一次。积压、损坏文件、隐藏目录和 `.nomedia` 都可能影响结果。扫描写入 Android MediaStore，Google 相册的展示、账号登录和云端备份由应用管理。

## 系统和可选组件

此版本仅提供 **Android 13 x86_64**。完整安装启用 Google 套件、Magisk、Google Pixel 属性、1080 × 1920、420 dpi、30 fps 和开机启动。自定义安装可分别关闭相关组件、修改分辨率和网络参数。指定机型属性不会赋予设备认证或云存储权益。

**MiXplorer 6.68.4 和 `nexus.xml` 默认启用**。安装器会下载并校验 MiXplorer，自动安装到 Android 主用户，并将内置配置写入 `/system/etc/sysconfig/nexus.xml`。自定义安装可关闭任一项或指定自己的 XML。新装默认安装并管理 LocalSend 1.19.0，可用 `--no-localsend` 跳过。

旧版 ReDroidBox 使用 `rbox update` 升级后会补齐缺失项，保留已有的 MiXplorer 和自定义 XML。详见[组件来源和许可](docs/components.md)。

## 开发与验证

在 Linux 环境运行 `bash ci/check.sh`，验证脚本语法、配置校验、ADB 访问策略、容器配置、媒体过滤和校验清单。`ci/check.yml.example` 是可选的 GitHub Actions 模板，可复制到 `.github/workflows/check.yml` 启用。媒体扫描器包含 [Java 源码](media-index/SharedIndexer.java) 和对应 DEX，[重建方法](docs/components.md)见组件说明。

项目原创代码采用 [MIT](LICENSE) 许可。
