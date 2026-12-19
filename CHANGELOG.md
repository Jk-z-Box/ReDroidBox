# 发布记录

## v1.2.0 · 2026-12-20

- 新增 Macvlan DHCP、自动续租、固定 MAC、DHCP 主机名、租约查询与手动续租。保留 Bridge 和静态模式，旧版升级保留原模式。
- DHCP 故障时回退 Bridge 并自动重试。网络状态和独立 ADB 连接管理使用当前租约中的实际地址。
- LocalSend 仍可安装和管理端口，改为手动打开。Android 重启与独立网卡重建都不会拉起它。

## v1.1.0 · 2026-12-20

- 新安装默认托管 LocalSend 1.19.0，提供 Bridge 局域网发现、可选 Macvlan 独立 IP、地址冲突检查和回退。
- 微力同步原生管理入口改用回环 HTTP，局域网使用 HTTPS，增加证书续期和远程管理检测。
- 网页控制增加 HTTP/3。管理菜单新增网络切换、LocalSend 端口和连接检测。保留 MiXplorer、内置 nexus.xml 和原有共享目录。
- 升级前建议执行 `rbox backup full`，共享文件另行备份。升级后如需托管 LocalSend，运行 `rbox localsend enable 6680`。

## v1.0.2 · 2026-12-16

- 默认安装 MiXplorer 6.68.4，内置 `nexus.xml`，自定义安装可分别关闭。
- 旧版升级保留已装的 MiXplorer 和已有 XML，补齐缺失项。
- 新增 `rbox android apk mixplorer`，健康检查核对包名和系统 XML 的 SHA-256。

## v1.0.1 · 2026-12-15

- 安装和升级在下载错误时自动重试，并使用 GitHub API 作为备用入口。
- 远程安装器内置对应版本的文件清单摘要，解压后先校验清单再执行部署。

## v1.0.0 · 2026-12-15

- 支持 Debian 13 amd64 上的 ReDroid Android 13 安装、中文菜单和 `rbox` 快捷指令。
- 提供可选 Google 套件、Magisk、Pixel 属性、本地 XML 和 APK 导入。
- 支持网页 HTTPS 登录、微力同步独立账户、密码修改、ADB 来源策略和 RSA 公钥管理。
- 提供四个共享目录、权限测试、Shared 实时监听、批量扫描与定期核对。
- 支持开机启动、健康检查、OMX 单独重启、备份恢复、修复、升级与分级卸载。
