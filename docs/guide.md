# ReDroidBox 管理手册

## 接管模式

适用于已有的特定手动部署。新装和标准 ReDroidBox 升级请使用后面的常规流程。安装器先核对以下条件。

- 原 Compose 项目 `redroid` 使用 `/opt/redroid/compose.yaml` 和 `/opt/redroid/rdctl`。容器名为 `redroid13`、`mywebscrcpy`、`redroid-caddy`，使用主机 IPv4 上的 5555 和 8443 端口。
- Android 数据仍在 `/opt/redroid/data`。宿主 `/mnt/data` 下有 Shared、VerySync、Download 和只读映射 Debian。
- 已安装独立的 `redroid-lan`、`redroid-shared-index`、`verysync`、`verysync-web` 和证书定时器。微力同步使用 8886 回环和 HTTPS 代理。此模式需要 v1.2 的独立网卡配置及对应脚本。
- 机器未被其他 rbox 安装占用。脚本不会接管任意 Docker 实例，也不会合并两套系统。

从源码包执行 `bash install.sh --adopt --check`。检查通过后，执行 `bash install.sh --adopt` 并确认。已核实的非交互环境可用 `--adopt --yes`。原服务不停止。接管标记保存在 `/etc/redroidbox/adopted.json`，管理程序位于 `/usr/local/lib/redroidbox`，入口为 `/usr/local/bin/rbox`。运行 `rbox` 进入 17 项中文菜单，`rbox help` 查看当前模式实际支持的命令。

| 操作 | 接管行为 |
|---|---|
| `rbox status`、`rbox doctor` | 实时读取原容器、服务、共享、证书、ADB、DHCP 和 Android 状态。保留原 ADB 策略 |
| `rbox start`、`rbox stop`、`rbox restart` | 操作现有 Android 和投屏容器，联动独立网络及媒体索引。微力同步单独控制 |
| `rbox web password`、`rbox sync password` | 修改对应密码前备份，重启相关服务并验证登录。输入两次新密码，失败时恢复原配置。主动修改网页凭据后，旧的明文 web.pass 仅在受限备份中保留 |
| `rbox adb clients`、`rbox adb info` | 查看连接及入口。Docker 端口映射和原 RSA 策略由旧部署控制，菜单不提供标准版的端口代理和白名单编辑 |
| `rbox storage test`、`rbox media check` | 用临时文件核对三个可写目录，检查只读映射。显示最近一次媒体索引核对结果，不重建映射 |
| `rbox network status`、`rbox network renew` | 使用原 redroid-lan 配置和服务。可修改分配模式、主机名、MAC 和 LocalSend 端口。LocalSend 保持手动启动 |
| `rbox autostart status` | 查看原有自启策略。on/off 作用于现有容器和服务，手工重建容器后需重新核对 |
| `rbox backup config` | root 私有配置归档与校验文件位于 `/opt/redroid/backup/rbox`，含凭据、密钥和证书，不含 Android 数据、微力同步索引或共享文件 |
| `rbox backup android`、`rbox restore` | 调用原 rdctl 冷备份和恢复，短暂停服。恢复仅接受原工具生成的 Android 备份，恢复 Android 数据与 Farm 状态。配置归档供人工核对和恢复，宿主文件请另行备份 |
| `rbox update --check`、`rbox update` | 检查正式版。只更新兼容管理程序，校验版本、兼容标记和清单。更新后健康检查失败则恢复上一版 |
| `rbox repair`、`rbox detach` | 修复只启动已有服务。撤销接管需要输入 DETACH，管理程序和标记移入受限备份目录，保留当前业务配置和原 rdctl |

下面各节主要说明标准安装。涉及重建镜像、重置系统或删除数据的标准安装操作在兼容模式中不可用。

## 首次安装

在专用 Debian 13 amd64 系统上以 root 运行 [README](../README.md) 中的安装命令。完整安装默认使用 `/opt/redroidbox` 和 `/mnt/data`，启用所有主要服务。安装目录须为空，四个待共享的子目录也须为空。已有 Docker 的主机需要 Compose V2。内核须提供 `binder_linux` 模块，优先使用 Debian 通用内核。请确保共享盘已挂载且写入 `/etc/fstab`。

完整安装和无人值守安装默认安装 MiXplorer 6.68.4，并写入内置 `nexus.xml`。自定义安装可分别关闭。命令行可传 `--no-mixplorer`、`--no-nexus`，JSON 可设置 `"mixplorer": false`、`"nexus": false`。使用 `--cache` 时可提供已校验的 `MiXplorer.apk`。安装器在 Android 启动后检查 `com.mixplorer`，已有版本会保留。

升级或修复时会补齐启用且缺失的组件。已有安装目录下的 `nexus.xml` 优先于内置文件。可用 `rbox doctor` 检查 Android 包和镜像内的 XML 校验值。

解压源码后也可直接使用以下可选参数。请使用 Debian 上的绝对路径。安装器会将 XML 校验并写入新镜像中的 `/system/etc/sysconfig/nexus.xml`，按文件名顺序安装指定目录第一层的 `.apk` 文件。

```bash
bash install.sh --localsend --nexus /root/import/nexus.xml --apk-dir /root/import/apks
```

无人值守安装可用 `bash install.sh --config /root/rbox-install.json`。文件应由 root 拥有，权限 600。必填字段是 `web_password` 和启用微力同步时的 `sync_password`。可选字段包括 `web_user`、`sync_user`、`ip`、`lan`、`dns`、`home`、`storage`、`adb_mode`、`rsa`、`web_port`、`adb_port`、`sync_port`。完整默认值见 [defaults](../lib/core.py)。安装文件包含明文密码，请在受限目录生成并于使用后妥善清理。不要将文件加入版本库。

`--cache /绝对路径` 可预置 [下载清单](../lib/build.py) 中同名文件。文件仍要通过 SHA-256 检查。Docker 基础镜像单独按摘要拉取或复用相同镜像 ID。缓存不包含系统软件源。

## 常用操作

使用 `rbox` 进入菜单，输入编号选择，输入 `0` 返回。支持以下快捷命令。

| 命令 | 功能 |
|---|---|
| `rbox status`、`rbox info`、`rbox doctor`、`rbox logs` | 运行状态、连接指引、健康检查、近期日志 |
| `rbox start`、`rbox stop`、`rbox restart` | 整套服务的启停。停止时移除容器，保留宿主数据 |
| `rbox autostart on`、`rbox autostart off` | 开关开机启动，当前运行状态不变 |
| `rbox config` | 调整主机 IP、局域网、Android DNS、分辨率、密度、帧率 |
| `rbox android` | 开关 Android、安装 APK、进入 Shell、查看或重启 OMX |
| `rbox web`、`rbox sync` | 各自服务的开关、端口、账户、日志 |
| `rbox storage`、`rbox media` | 目录映射与权限、媒体索引和补扫 |
| `rbox repair` | 重建镜像和服务，保留数据。会暂停服务 |
| `rbox update` | 检查 GitHub 最新正式版，确认后备份配置并升级 |
| `rbox uninstall` | 分级移除。删除数据需额外确认，宿主共享文件始终保留 |

调整分辨率或共享映射会重启容器。安装后可运行 `rbox android apk mixplorer`、`rbox android apk localsend` 或 `rbox android apk /root/import/app.apk`。请选用 x86_64 或通用 APK。

### 网页控制与微力同步

`rbox web user` 和 `rbox web password` 可分别修改网页账号和密码，现有网页连接会短暂中断。`rbox sync user` 会同时询问新用户名和密码，`rbox sync password` 只改密码。两者分别保存，即使安装时选择相同密码，后续改密也相互独立。

`rbox web cert` 显示本机 Caddy 根证书路径、指纹和有效期。在可信通道核对后，按需仅导入公开的 `root.crt`。微力同步使用单独生成的 `https-cert.pem`，可在主机上核对 `openssl x509 -in /var/lib/rbox-sync/state/https-cert.pem -noout -fingerprint -sha256 -dates`。日期异常先检查 `timedatectl`。切勿分发证书私钥。

打开微力同步管理页，自行配置同步设备、分享密钥和目录。若希望新照片进入媒体库，选择 `/mnt/data/Shared` 或其子目录。`rbox sync update` 会重新安装当前发布版锁定的微力同步版本。

### 局域网与远程管理

新安装默认安装 LocalSend 1.19.0，使用 TCP 和 UDP 6680。需要接收文件时请手动打开。托管会禁用该版本的开机接收器，网络服务不再拉起应用。进程关闭时，健康检查跳过端口检测。修改端口前结束传输，改完后手动重新打开。升级时保留已安装的应用，未托管的安装可用 `rbox localsend enable 6680` 开启管理。

交互安装预选 Macvlan DHCP。无人值守安装通过 `android_ip` 选择模式，留空表示 Bridge，设为 `"dhcp"` 表示自动获取，填写 IPv4 表示静态配置。可选字段包括 `android_mac`、`android_hostname`、`localsend`、`localsend_port`。独立网卡的 MAC 自动生成一次，保存在 `/etc/redroidbox/settings.json`，也可以指定唯一的单播 MAC。修改 MAC 后记得更新 DHCP 服务器的预留条目。

使用 BusyBox udhcpc 在 Android 的网络命名空间内申请和续租 IPv4。只更新独立接口及其专用路由表，要求分配的子网与配置的 LAN 一致。租约中的 DNS 可在状态中查看，Android 默认上网和解析继续使用原 Bridge 与 Android DNS 设置。Debian 的地址、默认路由和 DNS 不会被 DHCP 钩子改动。固定 MAC 无法保证 IP 不变，固定租约需到实际 DHCP 服务器上配置。

| 命令 | 操作 |
|---|---|
| `rbox network status` | 查看配置、当前模式和端口 |
| `rbox network switch dhcp` | 申请独立 IPv4，也可用 `rbox network dhcp` |
| `rbox network renew` | 立即续租，回退状态下立即重试 |
| `rbox network mac` | 修改固定 MAC，虚拟机克隆后应避免重复 |
| `rbox network hostname ReDroidBox` | 修改 DHCP 主机名 |
| `rbox network test` | 核对本机网络与托管应用。另用真实客户端查找设备 |
| `rbox network switch macvlan 192.0.2.17` | 将示例地址替换为已预留的同网段 IPv4 |
| `rbox network rollback` | 移除独立网卡，恢复 Bridge |
| `rbox localsend port 6680` | 更新 Android 偏好设置并重新启动应用。其他设备也要使用相同端口 |
| `rbox sync remote` | 检查未登录的请求是否被两处入口拒绝。授权的手机仍需验证实际远程会话 |
| `rbox cert renew` | 续签微力同步证书，重启其网页代理。核对新证书指纹后重新信任 |

Bridge 模式仅为托管的 LocalSend 转发同网段发现报文和文件传输，依赖 Docker 的 iptables 和 DOCKER-USER 链。Macvlan 模式在 Android 网络命名空间内另建 rdlan。Farm、宿主访问和外网默认路由继续走网桥。局域网和组播使用独立地址，微力同步继续运行在 Debian 上。独立网卡的 IPv6 入站和非局域网入站被阻止。独立地址上的 ADB 仅在主机 ADB 端口为 5555 且允许局域网访问时可用，白名单仍生效。改用其他端口时请连接主机地址。

仅静态模式需要将地址排除在动态地址池之外。切换前探测地址冲突并检查网关，切换失败会恢复原配置。启动时无法创建独立网卡则回退 Bridge。DHCP 客户端退出、租约失效或连续三次网关检查失败时，回退 Bridge 并每约两分钟重试。网络模式变化后，运行中的 LocalSend 如未加入新网卡组播，请手动重新打开。检查 `journalctl -u rbox-network`，排除地址冲突、多 MAC 限制、无线客户端隔离或组播过滤后重新切换。切换暂时中断独立地址的连接。

网页控制在同一端口发布 TCP 和 UDP，支持 HTTP/3。微力同步 LAN 入口仅接受配置网段的 HTTPS 访问，独立代理转发到本机回环 HTTP。每天检查证书，剩余不足 30 天自动续签。远程管理需要完成配对并授予权限。

### 远程 ADB 与 scrcpy

在客户端安装 adb 和 scrcpy，用 `rbox info` 输出的实际地址连接。首次连接请通过可信的网页投屏核对并批准客户端，或者将客户端的 `adbkey.pub` 公钥复制到 Debian，运行 `rbox adb auth add /root/adbkey.pub`。导入和撤销密钥会重启 Android。请勿传输客户端私钥。

| 命令 | 作用 |
|---|---|
| `rbox adb info`、`rbox adb clients` | 查看连接命令、来源及内部 Farm 连接 |
| `rbox adb on`、`rbox adb off` | 恢复局域网转发、关闭外部转发 |
| `rbox adb port 5555` | 修改主机端口，现有外部连接会断开 |
| `rbox adb access local` | 仅本机回环地址，可配合 SSH 隧道 |
| `rbox adb access lan` | 仅设置中的 IPv4 局域网 |
| `rbox adb whitelist 192.0.2.7 198.51.100.0/28` | 用传入的 IP 和 CIDR 替换白名单并立即启用。示例地址需替换 |
| `rbox adb access all` | 确认后允许所有 IPv4 来源，仍只绑定指定主机地址 |
| `rbox adb auth` | 列出、添加、撤销、清除外部公钥，修复内部授权或开关 RSA |
| `rbox adb disconnect all` | 断开外部连接，也可把 all 换成单个来源 IP |
| `rbox adb reset` | 恢复局域网、5555、RSA，清空网络白名单，保留已授权公钥 |
| `rbox adb doctor`、`rbox adb logs` | 检查服务和查看转发日志 |

外部 ADB 经 Debian 上的 TCP 转发服务接入。内部 Farm 使用独立密钥从 Docker 网络访问。网络白名单控制主机转发入口和独立地址的 ADB，Docker 网络和主机上的直接连接需另行隔离。访问范围与 RSA 认证是两个设置。关闭 RSA 后可直接控制 Android，务必保持启用。

### 存储和媒体

`rbox storage add` 将新目录以同名路径映射到 Android。`rbox storage mode` 切换 Android 读写或只读。`rbox storage remove` 解除映射并保留宿主文件和已有 ACL。`Shared` 是必需目录。`rbox storage repair` 重设顶层和默认 ACL，已有文件的独立权限可能仍需检查。`rbox storage test` 会创建并清理随机测试文件。

扫描器使用 inotify 和 Android MediaScannerConnection。它监听新增子目录、写入关闭、重命名和删除，定期与 MediaStore 核对。跳过符号链接、隐藏路径、临时文件和 `.nomedia` 目录。`rbox media config` 的三项参数依次为单批上限、静默秒数和定期核对秒数。重复失败的文件会延迟重试。

- `rbox media check` 核对宿主与媒体库记录，`rbox media logs` 查看提交和验证数量。
- `rbox media scan` 和 `rbox media retry` 重启扫描进程并核对差异。`rbox media fullscan` 需确认后重新提交全部符合条件的文件。
- `rbox media off` 或 `rbox media on` 开关自动扫描。大量文件初次导入会增加 I/O 和 CPU 用量。
- 网页视频与扫描同时卡顿时先检查 `rbox android omx`。如有需要，`rbox android omx restart` 单独重启编解码服务，可能中断投屏。

## 备份与恢复

备份保存在安装目录的 `backups/`，同时生成 SHA-256 文件。请将两者加密另存。Android 和完整备份会暂停服务。

| 命令 | 包含范围 |
|---|---|
| `rbox backup config` | 项目配置、密钥、网页配置、可选 XML。微力同步账户和 Android 端密钥授权不在此范围 |
| `rbox backup android` | Android 数据目录 |
| `rbox backup full` | 上述内容及 Farm、网页 TLS、微力同步的状态目录 |

**所有类型均不包含共享盘、容器镜像和软件缓存。** 另行备份共享文件。用 `rbox restore` 选择本机可信备份，校验通过后输入 `RESTORE`。安装与共享路径、地址、映射、镜像选项等需要匹配。恢复前务必保证空间足够，恢复后原目录以 `.prev-*` 留存。该功能用于同一套部署。

## 故障处理

- 先检查 `rbox status`、`rbox doctor`、`rbox logs`。启动中请等待主服务变为 active 再检查。
- 下载失败时检查 DNS、时间和 GitHub、Docker Hub、微力同步下载站的连通性。已生成配置时使用 `rbox repair` 重试。不要跳过校验。
- IP 变动时先确认新地址已经分配给主机，再用 `rbox config` 同时修改 IP 和网段，随后运行 `rbox start`。
- 独立部署、重名用户或非空数据目录会阻止新装。卸载模式 1 保留程序，可用 `rbox repair` 恢复。彻底清理模式仍保留备份、共享文件、已有 ACL、系统用户、Debian 软件包和 Docker 镜像。
