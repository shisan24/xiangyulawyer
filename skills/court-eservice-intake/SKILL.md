---
name: court-eservice-intake
description: 收到法院送达短信/链接、起诉状、传票时：浏览器直读、签收红线、取回清单、关联检索。
version: 1.0.0
author: xiangyulawyer
source: https://github.com/shisan24/xiangyulawyer
---

> © 2026 xiangyulawyer（github.com/shisan24/xiangyulawyer）· 本技能由作者从执业实务中提炼，公开版本仅保留方法框架与通用清单，不含任何个案信息。转载或引用请署名。

# court-eservice-intake

**适用场景**：收到法院送达短信/链接、起诉状、传票时：浏览器直读、签收红线、取回清单、关联检索。

# 法院电子送达与应诉启动
**材料闸门**：送达批次常有多份文书，逐份下载、逐份读完并登记清点表（含未送达成功的项）；清点表仍有未读、部分或缺失时不出应诉方案，规则见 `HERMES_HOME/lawyer-os/material-read-gate.md`。

## 一、送达链接可以直接看——不要报告“打不开”
- 用真实浏览器加载（playwright 工具）：`init_browser(url)` → `get_text_snapshot` / `get_screenshot`（结构复杂时用 `get_full_snapshot`）；
