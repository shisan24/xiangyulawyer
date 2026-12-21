---
name: seal-extraction-redraw
description: 从照片/扫描件提取红章或重绘电子章
version: 1.0.0
author: xiangyulawyer
source: https://github.com/shisan24/xiangyulawyer
---

> © 2026 xiangyulawyer（github.com/shisan24/xiangyulawyer）· 本技能由作者从执业实务中提炼，公开版本仅保留方法框架与通用清单，不含任何个案信息。转载或引用请署名。

# seal-extraction-redraw

**适用场景**：从照片/扫描件提取红章或重绘电子章

## 2 红墨通道：用 Lab a*，不要 HSV
- 淡墨（编号、细笔画）a* 常只有 10–15：`(a-3)/19` 映射会偏淡，后续清理/曲线一压就断笔；原印修复版必须用敏感映射 `clip((a-2.2)/12.5, 0, 1)`（见第 4 节），标准映射留给重绘比对。

## 4 去黑字、修洞（原印提取修复版）
- 结构件单独拟合回填：圆环缺口按拟合圆环补；五角星按五角星参数（中心、外半径、朝向、内径比 0.382）4× 超采样 fillPoly 回填，优化 IoU 得参数；面积核对 `5·R·r·sin36°` 与观测星像素面积一致即参数对。

## 6 交付
- 交付说明里如实写修补缺损（被黑字整段盖住的「天」字、编号中段等是推断还原的），并给 Word 用法一句（衬于文字下方、锁定纵横比、高 4.2cm）。
- 落盘后必须读回核验：`os.listdir` 列出文件+大小；Windows 上 cv2 对中文路径静默失败（见坑速查）。
