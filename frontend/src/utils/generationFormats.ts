/**
 * 成品格式的展示元数据（ADR-0007 决策 2 收口）。
 *
 * 组件 `GenerationPanel.vue` 的格式选择卡与生成按钮文案都读这一份，避免各处
 * 硬编码：「哪些格式可选」「每种格式的一句话说明」。ADR-0007 决策 2 / 4 起
 * 成品只收 Word 与 Markdown 大纲两种（html / pptx / pdf 已随 ADR-0007 切除）。
 */

import type { GenerationFormat } from '../api/client'

/** 单个格式选项的展示元数据。 */
export interface GenerationFormatOption {
  format: GenerationFormat
  /** 卡片标题（radio 旁的粗体名）。 */
  title: string
  /** 卡片一句话说明（选择前即可见）。 */
  desc: string
}

/** 成品格式的可选清单与展示文案。 */
export function formatOptions(): GenerationFormatOption[] {
  return [
    {
      format: 'docx',
      title: 'Word 文档',
      desc: '按内置默认排版写入并回读校验；产出 .docx'
    },
    {
      format: 'markdown',
      title: 'Markdown 大纲',
      desc: '方案正文原样落成 .md（outline- 前缀），不调模型、不套排版'
    }
  ]
}

/** 按格式取卡片元数据（未知格式回退到以格式名本身兜底，保持返回类型完整）。 */
export function formatMeta(format: GenerationFormat): GenerationFormatOption {
  return formatOptions().find((o) => o.format === format) ?? {
    format,
    title: format,
    desc: ''
  }
}
