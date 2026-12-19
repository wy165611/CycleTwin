---
name: CycleTwin
description: 研究工作台与 Agent 研究助手的视觉参考。未加 agent 前缀的尺寸与色值取自工作台。
colors:
  paper: "#ffffff"
  ground: "#f4f6fa"
  line: "#e1e6ee"
  line-strong: "#cfd7e4"
  ink: "#161e2e"
  body: "#344157"
  muted: "#5b6980"
  blue: "#2452cc"
  hover: "#193fa8"
  soft: "#eaf0ff"
  teal: "#16796e"
  orange: "#e67c36"
  agent-sidebar: "#f5f6f8"
  agent-ink: "#161b26"
  agent-body: "#344054"
typography:
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", system-ui, sans-serif'
    fontSize: "0.9375rem"
    lineHeight: 1.6
  page:
    fontSize: "1.375rem"
    fontWeight: 660
    lineHeight: 1.4
    letterSpacing: "-0.025em"
  panel:
    fontSize: "1.0625rem"
    fontWeight: 650
    lineHeight: 1.4
  measure:
    fontSize: "2.875rem"
    fontWeight: 660
    lineHeight: 1.15
    letterSpacing: "-0.035em"
  control:
    fontSize: "0.875rem"
    fontWeight: 550
    lineHeight: 1.4
  tag:
    fontSize: "0.78125rem"
    fontWeight: 550
    lineHeight: 1.5
  agent-body:
    fontFamily: '"Geist", "Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", system-ui, sans-serif'
    fontSize: "1rem"
    lineHeight: 1.65
rounded:
  tag: "6px"
  control: "8px"
  nav: "9px"
  radius: "15px"
  dialog: "16px"
spacing:
  space: "24px"
  inset: "26px"
  group: "12px"
components:
  button-primary:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.paper}"
    typography: "{typography.control}"
    rounded: "{rounded.control}"
    height: "38px"
    padding: "0 15px"
  button-primary-hover:
    backgroundColor: "{colors.hover}"
  button-secondary:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.body}"
    typography: "{typography.control}"
    rounded: "{rounded.control}"
    height: "38px"
    padding: "0 15px"
  button-icon:
    textColor: "{colors.muted}"
    rounded: "{rounded.control}"
    width: "38px"
    height: "38px"
  link-detail:
    textColor: "{colors.blue}"
    rounded: "{rounded.control}"
  nav-current:
    backgroundColor: "{colors.soft}"
    textColor: "#1c49c2"
    rounded: "{rounded.nav}"
    padding: "0 14px"
  tag-demo:
    backgroundColor: "#fff3d9"
    textColor: "#83510c"
    rounded: "{rounded.tag}"
    typography: "{typography.tag}"
    padding: "3px 9px"
  dataset-select:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.control}"
    height: "38px"
  view-selected:
    textColor: "{colors.blue}"
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.tag}"
    padding: "0 11px"
    height: "30px"
  panel:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.radius}"
    padding: "21px 26px 23px"
  section-readout:
    textColor: "{colors.ink}"
    typography: "{typography.measure}"
---
# CycleTwin 界面设计规范

## Overview

浅色界面把路段示意、断面读数和可复核的记录放在一起。图形表达空间关系，紧邻的文字说明尺度、单位与来源。

工作台以图表对照为主，Agent 为连续阅读留出更多行距。两处都以钴蓝标出操作和选择，用细线划分内容。

- 白色表面、雾灰分区与石墨色文字。
- 数字等宽对齐，读数旁保留单位和含义。
- 病害区间同时使用颜色、斜纹和文字图例。

## Colors

### 主要操作

- 钴蓝（`blue`）在两处都用于主操作。工作台也用它标出选中断面、滑杆位置和详情链接，浅蓝（`soft`）衬托当前导航项。

### 断面图例

- 青绿（`teal`）与橙色（`orange`）是工作台自由区间和病害占用的图例色。横向分布条用青绿实色（#187f76）和双色斜纹（#da6929、#f59d58），道路上的病害沿用斜纹。

### 背景和文字

- 工作台在雾灰底（`ground`）上放白色面板（`paper`）。分区用 `line`，输入边框用 `line-strong`。从标题到正文、注释依次用 `ink`、`body`、`muted`。
- Agent 的主阅读区为白色，侧栏用 `agent-sidebar`，标题和正文分别用 `agent-ink` 与 `agent-body`。

## Typography

两处都开启 `tabular-nums`。中文沿用系统无衬线字体。Agent 的西文优先使用 Geist、Inter，快捷键和部分代码另用等宽字体。

### 字号层级

- 工作台页标题、面板标题、正文和控件依次为 22、17、15、14 px，按浏览器默认字号 16 px 换算。
- 最大连续净宽单独放大到 46 px，单位缩至 18 px。宽度不超过 800 px 时读数为 36 px。
- 屏宽不超过 550 px 时页标题、面板标题和正文缩至 18、16、14 px。Agent 默认正文为 16 px，行高为字号的 1.65 倍。

## Layout

工作台默认侧栏宽 218 px，内容区最宽 1536 px。常规面板间距为 24 px，左右内边距为 26 px。宽屏高度不超过 940、860 px 时，间距分别收至 20、16 px。

主图与断面数据共用面板，右栏默认取 31%，最窄 310 px。宽度不超过 1100 px 时右栏改为 280 px，下方两栏纵排。宽度不超过 970 px 时，断面读数移至图下。工作台在 800 px 及以下切换为抽屉导航，Agent 的默认侧栏为 224 px，抽屉切换点为 860 px。

## Elevation & Depth

工作台的常规面板只用 1 px 分隔线。视角选中项用轻阴影（`0 1px 4px #22365e20`），短时提示和对话框依次加深。Agent 的路径节点另有轻阴影，鼠标悬停或键盘聚焦时提高层次。

## Shapes

工作台标签与分段按钮内层用 6 px 圆角，常规控件用 8 px，导航项用 9 px。面板常规为 15 px，手机窄屏为 13 px。Agent 保留胶囊形环境标签和分段控件。

## Components

- **操作按钮**　主按钮用蓝底白字，悬停变深，按下再加深。次按钮用白底和细边框，悬停时边框变蓝。工作台禁用按钮降至一半不透明度。
- **导航与输入**　当前模块用浅蓝底、较粗的蓝字和 `aria-current` 标识。数据集选择框由图标、名称和下拉箭头组成。工作台默认键盘焦点线宽 3 px，搜索框聚焦时在外层显示轮廓。
- **状态标签**　合成演示用浅黄底和棕字。流程通过、失败、跳过或待处理分别配绿色、红色或灰色背景，并写出状态。
- **视角与断面**　视角按钮通过 `aria-pressed` 表示选择。断面位置、横向区间和最大连续净宽对应同一条记录。自由总宽和最大连续净宽分开列示。
- **图表与明细**　行为比例旁列出发生数与可判定数。窄屏表格改为带字段名的分组记录。空面板写明缺失原因和可用操作。

## Do's and Don'ts

- 在断面图附近保留来源、尺度等级和米制单位。
- 为状态颜色补充文字，为图标按钮提供可读名称。
- 分别展示自由总宽与最大连续净宽，并保留未知观测的数量。缺失数据用“未测量”或“—”表示。
