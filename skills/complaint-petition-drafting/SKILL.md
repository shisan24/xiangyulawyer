---
name: complaint-petition-drafting
description: 起草/完善投诉、举报、信访（上访）材料——先例检索、体例、事实核验、按当事人原稿成稿（含改动清单）。
version: 1.0.0
author: xiangyulawyer
source: https://github.com/shisan24/xiangyulawyer
---

> © 2026 xiangyulawyer（github.com/shisan24/xiangyulawyer）· 本技能由作者从执业实务中提炼，公开版本仅保留方法框架与通用清单，不含任何个案信息。转载或引用请署名。

# complaint-petition-drafting

**适用场景**：起草/完善投诉、举报、信访（上访）材料——先例检索、体例、事实核验、按当事人原稿成稿（含改动清单）。

# 投诉／举报／信访材料办理（监督类对外材料）
边界：程序内主张文书（异议书、监督申请书、再审申请书等）走 `legal-procedural-documents`；报案／控告提交公安、检察的材料走 `police-submission-review`；对外公文与商务函件走 `government-filing-review`。

## 三、成稿规则
1. 不倒签落款日期（日期留空待签署）；需要覆盖既往事项时用「追认／确认」结构，不做时间回填。

## 五、核验与交付
1. 成稿读回断言关键串（人名、案号、引语、决定书文号）＋导出 PDF 逐页渲染目检；多页材料把落款收进正文末页（方法见 `office-pyword`「单页收敛与渲染目检」节）。

## 六、与在办诉讼并行时的口径隔离
同一批事实同时走诉讼与举报时，两个渠道的定性必须分开，不能互借：
1. **举报材料不得与在办案件的陈述相反。** 常见的两处冲突：审级状态（已终审却写“正在上诉”）与金额口径（成本表、台账、诉请三处不同）；定稿前逐项比对诉讼文书最新版本。
