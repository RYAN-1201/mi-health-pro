# 第三方说明

Mi Health Pro 的协议实现是对小米运动健康私有接口的**独立实现**，实现依据来自以下
开源项目的公开代码（仅作为协议事实来源，未逐行复制）。这些项目不属于本项目，
也不对其提供任何担保。

| 项目 | 版权 | 许可证 | 本项目使用方式 |
| --- | --- | --- | --- |
| [HUAYUE1024/mi-fitness-mcp-cn](https://github.com/HUAYUE1024/mi-fitness-mcp-cn) | © 2026 Aleksej Kubulashvili | MIT | 参考：云端签名、分块同步、游标推进、声明式表结构 |
| [lyizhuo/mi-health-mcp](https://github.com/lyizhuo/mi-health-mcp) | © 2026 Aleksej Kubulashvili | MIT | 参考：扫码登录轮询、任务队列、Fernet 凭据存储、MCP 传输 |
| [batareya16/MiFitnessHass](https://github.com/batareya16/MiFitnessHass) | © 2026 batareya16 | MIT | 参考：serviceLogin 流程、STS Cookie、Dalvik UA 说明 |
| [ilyasaftr/better-mi-fitness-sync](https://github.com/ilyasaftr/better-mi-fitness-sync) | © 2026 Ilyasa Fathur Rahman | MIT | **派生代码**：`backend/mihp/xiaomi/fds.py` 移植了其 FDS 下载、密钥派生、AES 解密，以及运动记录文件与经典 GPS 文件的精确格式（`miclient` 的 `fds/` 与 `gps/`）。其启发式解码（按数值范围猜测心率/配速/步频）**未移植**。许可证全文见下方 |
| [shkyyy18/mi_fitness_data_bridge](https://github.com/shkyyy18/mi_fitness_data_bridge) | © 2026 Aleksej Kubulashvili | **AGPL-3.0-only** | **未复用任何代码**。仅阅读以确认字段语义（如 `muscle_rate` 为百分比） |

## 许可证边界

- 上表前四项均为 MIT，允许在保留版权与许可声明的前提下复用。
- `mi_fitness_data_bridge` 的新代码为 AGPL-3.0-only。由于其网络条款会要求通过网络
  提供服务的衍生作品整体以 AGPL 开源，本项目**没有**复制它的代码。运动秒级明细与
  GPS 轨迹从 MIT 许可的 `better-mi-fitness-sync`（`miclient`）派生。

## better-mi-fitness-sync 许可证

```
MIT License

Copyright (c) 2026 Ilyasa Fathur Rahman

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 商标

小米、Mi Fitness、小米运动健康是小米公司的商标。本项目为非官方项目，与小米公司
无隶属、赞助或背书关系。
