import fs from 'node:fs'
import path from 'node:path'
import { parse as parseJavaScript, parseExpression } from '@babel/parser'
import { parse as parseVue } from '@vue/compiler-sfc'
import { baseCompile } from '@intlify/message-compiler'
import {
  language,
  languageTag,
  localizedError,
  setLanguage,
  t,
  translateError,
} from '../src/i18n/index.js'

const root = path.resolve('src')
const languages = ['vi', 'en', 'ko']
const issues = []
const visibleAttributes = new Set([
  'alt',
  'aria-label',
  'aria-description',
  'label',
  'placeholder',
  'title',
])
const productText = new Set([
  'SmartCall',
  'SmartCall Web',
  '• SmartCall Web v2.0',
  'Single ID',
  'DTMF',
  'dB',
  'Hz',
  'SIP',
  'WebRTC',
  'Esc',
])

/** Duyệt cây từ điển để so sánh đầy đủ key lá thay vì so sánh cấp cao nhất. */
function flattenMessages(tree, prefix = '', messages = new Map()) {
  for (const [part, value] of Object.entries(tree)) {
    const key = prefix ? prefix + '.' + part : part
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      flattenMessages(value, key, messages)
    } else {
      messages.set(key, value)
    }
  }
  return messages
}

/** Lấy tên tham số nội suy để bản dịch không làm mất giá trị động như tên người hay site. */
function placeholders(message) {
  return [...new Set(Array.from(message.matchAll(/\{([a-zA-Z_]\w*)\}/g), readPlaceholder))]
    .sort()
    .join(',')
}

/** Lấy phần tên từ kết quả so khớp một tham số nội suy. */
function readPlaceholder(match) {
  return match[1]
}

/** Đọc một bộ từ điển và kiểm tra cú pháp thực tế mà Vue I18n sẽ dùng để hiển thị. */
function readMessages(language) {
  const file = path.join(root, 'locales', language + '.json')
  const messages = flattenMessages(JSON.parse(fs.readFileSync(file, 'utf8')))
  for (const [key, value] of messages) {
    if (typeof value !== 'string' || !value.trim()) {
      issues.push(language + ': thiếu nội dung ' + key)
      continue
    }
    baseCompile(value, { onError: reportCompilerError })

    /** Ghi cả locale và key khi Vue I18n không biên dịch được một chuỗi. */
    function reportCompilerError(error) {
      issues.push(language + ': ' + key + ': ' + error.message)
    }
  }
  return messages
}

const [vi, en, ko] = languages.map(readMessages)
const allKeys = new Set([...vi.keys(), ...en.keys(), ...ko.keys()])
for (const key of allKeys) {
  for (const [language, messages] of [
    ['vi', vi],
    ['en', en],
    ['ko', ko],
  ]) {
    const value = messages.get(key)
    if (value === undefined) issues.push(language + ': thiếu key ' + key)
    else if (
      typeof value === 'string' &&
      typeof vi.get(key) === 'string' &&
      placeholders(value) !== placeholders(vi.get(key))
    ) {
      issues.push(language + ': tham số không khớp tiếng Việt tại ' + key)
    }
  }
}

/** Duyệt AST Babel để tìm cả key tĩnh trong script và biểu thức trong template. */
function walkNode(node, visit) {
  if (!node || typeof node !== 'object') return
  if (node.type) visit(node)
  for (const [property, value] of Object.entries(node)) {
    if (['loc', 'start', 'end', 'extra', 'comments', 'tokens'].includes(property)) continue
    if (Array.isArray(value)) {
      for (const item of value) walkNode(item, visit)
    } else {
      walkNode(value, visit)
    }
  }
}

/** Báo chuỗi hiển thị viết trực tiếp trong template, giữ nguyên thương hiệu và đơn vị kỹ thuật. */
function checkRawText(value, file, line) {
  const normalized = value.trim().replace(/\s+/g, ' ')
  if (/\p{L}/u.test(normalized) && !productText.has(normalized)) {
    issues.push(file + ':' + line + ': chữ hiển thị ngoài từ điển: ' + normalized)
  }
}

/** Chỉ duyệt nhánh trả nội dung để tránh xem literal điều kiện hoặc CSS là thông điệp hiển thị. */
function checkExpressionOutput(node, file, line) {
  if (!node) return
  if (node.type === 'StringLiteral') checkRawText(node.value, file, line)
  else if (node.type === 'TemplateLiteral') {
    for (const part of node.quasis) checkRawText(part.value.cooked || '', file, line)
  } else if (node.type === 'ConditionalExpression') {
    checkExpressionOutput(node.consequent, file, line)
    checkExpressionOutput(node.alternate, file, line)
  } else if (node.type === 'LogicalExpression') {
    if (node.operator !== '&&') checkExpressionOutput(node.left, file, line)
    checkExpressionOutput(node.right, file, line)
  } else if (node.type === 'BinaryExpression' && node.operator === '+') {
    checkExpressionOutput(node.left, file, line)
    checkExpressionOutput(node.right, file, line)
  }
}

/** Kiểm tra lời gọi dịch với key tĩnh. Key ghép được kiểm tra cùng bộ giá trị hữu hạn khi test. */
function checkTranslationCall(node, file) {
  const call = ['CallExpression', 'OptionalCallExpression'].includes(node.type)
  if (!call && node.type !== 'ObjectProperty') return
  const key = call ? node.arguments[0] : node.value
  const name = call ? node.callee.name : node.key.name
  if (
    key?.type === 'StringLiteral' &&
    ((call && ['t', 'localizedError'].includes(name)) ||
      (!call && ['labelKey', 'titleKey'].includes(name)))
  ) {
    if (!vi.has(key.value)) issues.push(file + ': key chưa khai báo: ' + key.value)
  }
  const fallback = call && name === 'translateError' && node.arguments[1]
  if (fallback?.type === 'StringLiteral' && !vi.has(fallback.value)) {
    issues.push(file + ': key dự phòng chưa khai báo: ' + fallback.value)
  }
}

/** Rà một biểu thức Vue để kiểm tra key và các nhánh hiển thị nội dung. */
function checkExpression(expression, file, line, visible) {
  if (!expression?.content) return
  let node
  try {
    node = parseExpression(expression.content)
  } catch {
    // Event handler nhiều câu lệnh và cú pháp v-for được Vue kiểm tra khi build.
    return
  }
  walkNode(node, inspectExpressionNode)
  if (visible) checkExpressionOutput(node, file, line)

  /** Kiểm tra một node của biểu thức template cùng tên file đang rà. */
  function inspectExpressionNode(current) {
    checkTranslationCall(current, file)
  }
}

/** Duyệt các vị trí template có thể hiển thị text hoặc cung cấp nhãn trợ năng. */
function checkTemplate(node, file) {
  if (!node) return
  const line = node.loc?.start.line || 1
  if (node.type === 2) checkRawText(node.content, file, line)
  if (node.type === 5) checkExpression(node.content, file, line, true)
  for (const prop of node.props || []) {
    if (prop.type === 6 && visibleAttributes.has(prop.name)) {
      checkRawText(prop.value?.content || '', file, prop.loc.start.line)
    }
    if (prop.type === 7) {
      checkExpression(
        prop.exp,
        file,
        prop.loc.start.line,
        prop.name === 'bind' && visibleAttributes.has(prop.arg?.content),
      )
    }
  }
  for (const child of node.children || []) checkTemplate(child, file)
}

/** Rà source Web bằng parser để bỏ qua comment và style khi kiểm tra giao diện. */
function checkSources(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const fullPath = path.join(directory, entry.name)
    if (entry.isDirectory()) {
      checkSources(fullPath)
      continue
    }
    if (!/\.(vue|js)$/.test(entry.name)) continue
    const file = path.relative(root, fullPath)
    const source = fs.readFileSync(fullPath, 'utf8')
    const descriptor = entry.name.endsWith('.vue') ? parseVue(source).descriptor : null
    if (descriptor) checkTemplate(descriptor.template?.ast, file)
    const javascript = descriptor
      ? descriptor.scriptSetup?.content || descriptor.script?.content || ''
      : source
    walkNode(parseJavaScript(javascript, { sourceType: 'module' }), inspectScriptNode)

    /** Kiểm tra một node script theo từ điển của ứng dụng. */
    function inspectScriptNode(node) {
      checkTranslationCall(node, file)
    }
  }
}

checkSources(root)
if (!issues.length) {
  const selectedLanguage = language.value
  const error = localizedError('app.callMissed', { name: 'Fixture' })
  for (const [code, tag, messages] of [
    ['vi', 'vi-VN', vi],
    ['en', 'en', en],
    ['ko', 'ko-KR', ko],
  ]) {
    setLanguage(code)
    if (languageTag.value !== tag || t('route.calls') !== messages.get('route.calls')) {
      issues.push(code + ': không áp dụng ngôn ngữ khi đổi lựa chọn')
    }
    if (translateError(error) !== messages.get('app.callMissed').replace('{name}', 'Fixture')) {
      issues.push(code + ': lỗi đã tạo không dịch lại theo ngôn ngữ mới')
    }
    if (
      translateError({ code: 'ID_TOKEN_INVALID' }) !==
      messages.get('errors.backend.ID_TOKEN_INVALID')
    ) {
      issues.push(code + ': mã lỗi Single ID không ánh xạ đến bản dịch')
    }
  }
  setLanguage(selectedLanguage)
}
if (issues.length) {
  console.error(issues.join('\n'))
  process.exitCode = 1
} else {
  console.log(
    'Đạt: ' +
      allKeys.size +
      ' key đồng bộ giữa vi, en, ko và không có chữ trực tiếp trong template.',
  )
}
