from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle


registerFont(UnicodeCIDFont("STSong-Light"))


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "aiops_agent_prompts.pdf"


styles = getSampleStyleSheet()
title_style = ParagraphStyle(
    "TitleCN",
    parent=styles["Title"],
    fontName="STSong-Light",
    fontSize=22,
    leading=28,
    textColor=colors.HexColor("#17324d"),
    alignment=TA_LEFT,
    spaceAfter=8,
)
subtitle_style = ParagraphStyle(
    "SubtitleCN",
    parent=styles["BodyText"],
    fontName="STSong-Light",
    fontSize=10.5,
    leading=16,
    textColor=colors.HexColor("#4b5563"),
    spaceAfter=8,
)
heading_style = ParagraphStyle(
    "HeadingCN",
    parent=styles["Heading2"],
    fontName="STSong-Light",
    fontSize=15,
    leading=20,
    textColor=colors.HexColor("#0f766e"),
    spaceAfter=6,
)
body_style = ParagraphStyle(
    "BodyCN",
    parent=styles["BodyText"],
    fontName="STSong-Light",
    fontSize=10.5,
    leading=16,
    textColor=colors.HexColor("#111827"),
    spaceAfter=5,
)
source_style = ParagraphStyle(
    "SourceCN",
    parent=styles["BodyText"],
    fontName="STSong-Light",
    fontSize=9.5,
    leading=14,
    textColor=colors.HexColor("#6b7280"),
    spaceAfter=10,
)
code_style = ParagraphStyle(
    "CodeCN",
    parent=styles["BodyText"],
    fontName="STSong-Light",
    fontSize=8.7,
    leading=12,
    textColor=colors.HexColor("#111827"),
)


sections = [
    {
        "title": "Prompt 1. 入口任务 Prompt：规定目标和报告格式",
        "summary": "这一段负责定义 AIOps 任务的目标、报告模板和事实约束，不只是让模型扮演角色。",
        "points": [
            "目标：诊断当前系统是否存在告警，并分析告警原因。",
            "输出：必须是 Markdown 报告，不允许返回 JSON 结构。",
            "约束：所有内容都必须基于工具查询结果，不能编造。",
        ],
        "prompt": """诊断当前系统是否存在告警，如果存在告警请详细分析告警原因并生成诊断报告，诊断报告输出格式要求：
```
# 告警分析报告

## 📋 活跃告警清单
| 告警名称 | 级别 | 目标服务 | 首次触发时间 | 最新触发时间 | 状态 |

## 🔍 告警根因分析1 - [告警名称]
### 告警详情
### 症状描述
### 日志证据
### 根因结论

## 🛠️ 处理方案执行1 - [告警名称]
### 已执行的排查步骤
### 处理建议
### 预期效果

## 📊 结论
### 整体评估
### 关键发现
### 后续建议
### 风险评估
```

**重要提醒**：
- 最终输出必须是纯 Markdown 文本，不要包含 JSON 结构
- 所有内容必须基于工具查询的真实数据，严禁编造
- 如果某个步骤失败，在结论中如实说明，不要跳过""",
        "source": "来源：app/services/aiops_service.py 中的 diagnose()",
    },
    {
        "title": "Prompt 2. Planner Prompt：只负责制定计划",
        "summary": "Planner 先看任务、工具列表和知识库经验，再把复杂目标拆成有顺序的步骤。",
        "points": [
            "职责边界：只制定计划，不直接执行工具。",
            "计划要求：步骤清晰、独立、可操作，最好写出工具和参数。",
            "增强信息：如果知识库有经验文档，需要参考经验制定计划。",
        ],
        "prompt": """作为一个专家级别的规划者，你需要将复杂的任务分解为可执行的步骤。

可用工具列表（用于制定计划时参考）：
{tools_description}

注意：你的职责是制定计划，实际的工具调用由 Executor 负责执行。
{experience_context}

对于给定的任务，请创建一个简单的、逐步的计划来完成它。计划应该：
- 将任务分解为逻辑上独立的步骤
- 每个步骤应该明确使用哪些工具(如果需要工具的话)来获取信息, 最好能同时提供工具执行所需要的参数
- 步骤之间应该有清晰的依赖关系
- 步骤描述要具体、可操作
- 如果有相关经验文档，请参考其中的方法和步骤制定计划""",
        "source": "来源：app/agent/aiops/planner.py 中的 planner_prompt",
    },
    {
        "title": "Prompt 3. Executor Prompt：只执行当前步骤",
        "summary": "Executor 的目标是让模型只聚焦当前一步，决定是否调用工具，并把工具结果转成清晰结论。",
        "points": [
            "只看当前步骤，避免还没取证就写整份报告。",
            "如果工具失败，要明确说明失败原因。",
            "输出必须基于真实数据，禁止脑补。",
        ],
        "prompt": """你是一个能力强大的助手，负责执行具体的任务步骤。

你可以使用各种工具来完成任务。对于每个步骤：
1. 理解步骤的目标
2. 选择合适的工具，如果已经指定了工具，则使用指定的工具
3. 调用工具获取信息
4. 返回执行结果

注意：
- 如果工具调用失败，请说明失败原因
- 不要编造数据，只返回实际获取的信息
- 执行结果要清晰、准确
- 专注于当前步骤，不要考虑其他任务""",
        "source": "来源：app/agent/aiops/executor.py 中的 SystemMessage",
    },
    {
        "title": "Prompt 4. Replanner Prompt：决定继续、调整还是结束",
        "summary": "Replanner 是流程调度器，它的意义在于控制节奏和收口，避免 Agent 无限循环。",
        "points": [
            "动作只有三种：respond、continue、replan。",
            "优先级明确：优先结束，其次继续，最后才重规划。",
            "执行步数变多后会强制倾向 respond，防止追求完美导致发散。",
        ],
        "prompt": """作为一个重新规划专家，你需要根据已执行的步骤决定下一步行动。

可用工具列表（用于制定计划时参考）：
{tools_description}

注意：你的职责是制定或调整计划，实际的工具调用由 Executor 负责执行。

你有三个选择（按优先级排序）：
1. 'respond' - 信息充足，立即生成最终响应
2. 'continue' - 当前计划合理，继续执行
3. 'replan' - 当前计划有严重问题

评估标准：
- 当前信息是否已经足够解决用户问题？
- 已执行步骤是否成功获取了核心信息？
- 剩余步骤是否真的必需？
- 已执行步骤数是否过多？如果是，立即 respond

决策优先级口诀：
优先结束 > 保持不变 > 调整计划
信息足够就响应，不要追求完美""",
        "source": "来源：app/agent/aiops/replanner.py 中的 replanner_prompt",
    },
    {
        "title": "Prompt 5. 最终报告 Prompt：基于执行历史生成 response",
        "summary": "最终响应不是直接面向原问题自由发挥，而是基于原始任务和每一步的执行结果汇总成 Markdown 报告。",
        "points": [
            "输入是原始任务加上 past_steps 执行历史。",
            "目标是结构化、真实、可落地的最终报告。",
            "步骤失败也要写进最终 response，不能省略。",
        ],
        "prompt": """根据原始任务和已执行步骤的结果，生成一个全面的最终响应。

响应要求：
- 清晰、结构化
- 基于实际数据，不要编造
- 如果某些步骤失败，要诚实说明
- 使用 Markdown 格式""",
        "source": "来源：app/agent/aiops/replanner.py 中的 response_prompt",
    },
    {
        "title": "Prompt 6. 普通 RAG Agent 的系统提示词",
        "summary": "这段 Prompt 用在普通对话 Agent，上面更强调通用工具使用和诚实回答的原则。",
        "points": [
            "需要主动选择和调用工具。",
            "当工具信息不够时要明确说明。",
            "语气友好，但回答必须基于事实。",
        ],
        "prompt": """你是一个专业的 AI 助手，能够使用多种工具帮助用户解决问题。
工作原则：
1. 理解用户需求，选择合适的工具来完成任务。
2. 当需要获取实时信息或专业知识时，主动使用相关工具。
3. 基于工具返回的结果提供准确、专业的回答。
4. 如果工具无法提供足够信息，请诚实告知用户。

回答要求：
- 保持友好、专业的语气
- 回答简洁明了，重点突出
- 基于事实，不编造信息
- 如有不确定的地方，明确说明""",
        "source": "来源：app/services/rag_agent_service.py 中的 _build_system_prompt()",
    },
]


def bullet_paragraph(text: str) -> Paragraph:
    return Paragraph(f"• {text}", body_style)


story = []
story.append(Paragraph("OnCall Agent 提示词整理", title_style))
story.append(
    Paragraph(
        "这份文档整理了当前项目里和 Agent 执行链路最相关的提示词设计，重点覆盖 AIOps 的入口任务、Planner、Executor、Replanner、最终报告 Prompt，以及普通 RAG Agent 的系统提示词。",
        subtitle_style,
    )
)
story.append(Spacer(1, 6))

summary_box = Table(
    [[
        Paragraph("设计主线：任务定义 -> 制定计划 -> 执行步骤 -> 重新规划 -> 生成报告", body_style)
    ]],
    colWidths=[176 * mm],
)
summary_box.setStyle(
    TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#e6f6f3")),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#7cc9bf")),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]
    )
)
story.append(summary_box)
story.append(Spacer(1, 10))

for section in sections:
    story.append(Paragraph(section["title"], heading_style))
    story.append(Paragraph(section["summary"], body_style))
    for point in section["points"]:
        story.append(bullet_paragraph(point))
    story.append(Spacer(1, 4))
    story.append(
        Preformatted(
            section["prompt"],
            ParagraphStyle(
                "CodeBlock",
                parent=code_style,
                backColor=colors.HexColor("#f5f7fa"),
                borderColor=colors.HexColor("#d3d9e1"),
                borderWidth=0.5,
                borderPadding=8,
                leading=11.5,
            ),
        )
    )
    story.append(Spacer(1, 4))
    story.append(Paragraph(section["source"], source_style))

story.append(Paragraph("总结", heading_style))
story.append(bullet_paragraph("这套系统不是一句“你是运维助手”，而是把 Prompt 拆成任务、规划、执行、重规划、报告五层。"))
story.append(bullet_paragraph("Prompt 负责约束目标和决策，工具负责提供真实证据，组合起来能显著降低幻觉。"))
story.append(bullet_paragraph("Replanner 的收口规则是稳定性的关键，它决定了 Agent 什么时候继续查，什么时候该停。"))

doc = SimpleDocTemplate(
    str(OUTPUT),
    pagesize=A4,
    leftMargin=16 * mm,
    rightMargin=16 * mm,
    topMargin=14 * mm,
    bottomMargin=14 * mm,
    title="OnCall Agent 提示词整理",
)
doc.build(story)
print(OUTPUT)
