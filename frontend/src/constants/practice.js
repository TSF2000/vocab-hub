// 翻译练习与作业共用的形式定义，避免两端文案/取值漂移。
export const PRACTICE_MODES = [
  { key: 'mix', glyph: '⇄', name: '混合', desc: '英→中 / 中→英 随机' },
  { key: 'en2zh', glyph: 'A', name: '英→中', desc: '看单词选中文释义' },
  { key: 'zh2en', glyph: '中', name: '中→英', desc: '看中文选对应单词' }
]

export const modeLabel = (key) =>
  PRACTICE_MODES.find((mode) => mode.key === key)?.name || '混合'
