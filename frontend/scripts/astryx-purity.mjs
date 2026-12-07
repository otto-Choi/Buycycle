import { execSync } from 'node:child_process'

const report = JSON.parse(execSync('pnpm exec astryx doctor --built . --json', { encoding: 'utf8' }))
const purity = report.data.checks.find(check => check.id === 'built-astryx-purity')
if (purity?.status !== 'pass') {
  console.error(`Astryx 규칙 위반 (frontend/AGENTS.md): ${purity?.message ?? '검사 결과 없음'}`)
  process.exit(1)
}
