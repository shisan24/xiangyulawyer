---
name: lawyer-workbench
description: 律师综合办理入口：接续案件、合同审查与修订、诉讼与二审、证据、常法顾问；先定位代理立场与版本再选专项。
version: 1.0.0
author: xiangyulawyer
source: https://github.com/shisan24/xiangyulawyer
---

> © 2026 xiangyulawyer（github.com/shisan24/xiangyulawyer）· 本技能由作者从执业实务中提炼，公开版本仅保留方法框架与通用清单，不含任何个案信息。转载或引用请署名。

# lawyer-workbench

**适用场景**：律师综合办理入口：接续案件、合同审查与修订、诉讼与二审、证据、常法顾问；先定位代理立场与版本再选专项。

## 接手与接续
首次进入法律任务，读取活动 HERMES_HOME/AGENTS.md 的当前规则；正文中需要的 lawyer-os 参考文件按任务加载。SOUL 提供稳定协作原则，personality 只是本次视角，不能变更代理立场或授权。
**条文与类案核验走专通道**：法律分析、意见书、文书里出现的每一条法条、时效、版本、地方标准，先加载 `legal-retrieval` 按其 CLI 前置执行（类案走 `case-retrieval`），不要先调元典等 MCP 法条接口；MCP 提示额度不足时直接切 CLI，不换接口重试。未走通道取得的条文只能标「未核实」，不得写成确定依据。

## 选择办理流程
| 请求 | 主技能 | 何时读本技能的参考流程 |
| 对外公文、商务函件（请示/报告/函/催告/整改/解除通知）审查修订 | `government-filing-review` |
| 合同变更、置换协议审查，盖章版核对 | `legal-agreement-amendment-review` |
| 刑事资金材料、关联民事案件审查 | `criminal-funds-document-review` |
周期性工作总结（「总结上周工作，合同和法律意见，时间、内容、公司全称」一类）不走上表，直接走 `time-bounded-work-summary`：按交付时间成表、公司全称回原文核、结尾列未决事项；同一报告的上一期先找回来，照它的章节与栏目出下一期，不重设版式。

## 深度与四种视角
普通事项直接完成主流程。事实高度争议、路径冲突、重大策略或明确要求深度分析，再加载 `legal-deep-analysis`；已明确要求多模型审查的按当前可用工具执行。多模型一致不能证明法律正确，单代理自我复核不能冒称独立评审。工具失败明确该步骤未完成，继续独立可做的核查。
