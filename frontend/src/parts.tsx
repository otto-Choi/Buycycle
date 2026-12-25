import { Banner } from '@astryxdesign/core/Banner'
import { Card } from '@astryxdesign/core/Card'
import { Heading } from '@astryxdesign/core/Heading'
import { HStack } from '@astryxdesign/core/HStack'
import { Link } from '@astryxdesign/core/Link'
import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { StatusDot } from '@astryxdesign/core/StatusDot'
import { Text } from '@astryxdesign/core/Text'
import { Token } from '@astryxdesign/core/Token'
import { VStack } from '@astryxdesign/core/VStack'
import type { ReactNode } from 'react'
import type { Info, ModeAmount, OrderView, RebalanceMode } from './api'

export function Page({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <VStack gap={4}>
      <HStack hAlign="between" vAlign="center" gap={3} wrap="wrap">
        <Heading level={2}>{title}</Heading>
        {actions}
      </HStack>
      {children}
    </VStack>
  )
}

export function Stock({ code, name }: { code: string; name: string }) {
  if (name === code) return code
  return (
    <HStack gap={2} vAlign="center">
      <Text>{name}</Text>
      <Text type="supporting" color="secondary">
        {code}
      </Text>
    </HStack>
  )
}

export function ErrorBanner({ message }: { message: string | null }) {
  return message ? <Banner status="error" title={message} /> : null
}

export function Note({ children }: { children: ReactNode }) {
  return (
    <Text type="supporting" color="secondary" display="block">
      {children}
    </Text>
  )
}

export function Lines({ text }: { text: string }) {
  return (
    <VStack gap={0.5}>
      {text.split('\n').map((line, index) => (
        <Text key={index} type="code" display="block">
          {line || ' '}
        </Text>
      ))}
    </VStack>
  )
}

export function Gain({ value, label }: { value: number; label: string }) {
  return <Token size="sm" label={label} color={value > 0 ? 'red' : value < 0 ? 'blue' : 'gray'} />
}

export function Figures({ items }: { items: [string, ReactNode][] }) {
  return (
    <MetadataList orientation="horizontal" columns="multi">
      {items.map(([label, value]) => (
        <MetadataListItem key={label} label={label}>
          <Text type="large" hasTabularNumbers>
            {value}
          </Text>
        </MetadataListItem>
      ))}
    </MetadataList>
  )
}

const ORDER_NOTICES: Record<string, 'error' | 'warning'> = { rejected: 'error', unknown: 'warning' }

export function OrderResults({ orders }: { orders: OrderView[] }) {
  return orders.map(order => (
    <Banner
      key={order.id}
      status={ORDER_NOTICES[order.status] ?? 'success'}
      title={`주문 ${order.id}번: ${order.side_label} ${order.status_label}`}
      description={`${order.stock_code} ${order.quantity}주, 시장가, 조회가 ${order.quoted_price.toLocaleString('ko-KR')}원 ${order.message ?? ''}`}
    />
  ))
}

type AmountInputProps = {
  label: string
  description?: string
  value: number
  min?: number
  step?: number
  onChange: (amount: number) => void
}

export function AmountInput(props: AmountInputProps) {
  return <NumberInput {...props} isIntegerOnly formatValue={amount => amount.toLocaleString('ko-KR')} />
}

export const FORM_WIDTH = 480

const AMOUNT_HELP: Record<RebalanceMode, string> = {
  buy: '매수에 쓸 금액입니다.',
  sell: '매도할 금액입니다. 0이면 목표를 넘친 몫만 팝니다.',
  both: '추가로 넣을 금액입니다. 0이면 지금 자산 안에서 맞추고, 음수면 그만큼 인출합니다.',
}

export function ModeAmountFields({
  info,
  value,
  onChange,
}: {
  info: Info
  value: ModeAmount
  onChange: (value: ModeAmount) => void
}) {
  return (
    <VStack gap={3} maxWidth={FORM_WIDTH}>
      <SegmentedControl
        label="방식"
        value={value.mode}
        onChange={mode => onChange({ ...value, mode: mode as RebalanceMode })}
      >
        {info.rebalance_modes.map(option => (
          <SegmentedControlItem key={option.value} value={option.value} label={option.label} />
        ))}
      </SegmentedControl>
      <AmountInput
        label="금액(원)"
        description={AMOUNT_HELP[value.mode]}
        value={value.amount}
        step={100_000}
        onChange={amount => onChange({ ...value, amount })}
      />
    </VStack>
  )
}

export function FormCard({ isRow = false, children }: { isRow?: boolean; children: ReactNode }) {
  return (
    <Card>
      {isRow ? (
        <HStack gap={3} vAlign="end" wrap="wrap">
          {children}
        </HStack>
      ) : (
        <VStack gap={4}>{children}</VStack>
      )}
    </Card>
  )
}

export function Status({ tone, label }: { tone: 'success' | 'warning' | 'error' | 'accent' | 'neutral'; label: string }) {
  return (
    <HStack gap={2} vAlign="center">
      <StatusDot variant={tone} label={label} />
      <Text>{label}</Text>
    </HStack>
  )
}

export function Tile({ label, value, note, tag }: { label: string; value: string; note?: string; tag?: ReactNode }) {
  return (
    <Card>
      <VStack gap={2}>
        <Heading level={4} accessibilityLevel={3}>
          {label}
        </Heading>
        <Heading level={2} accessibilityLevel={4}>
          {value}
        </Heading>
        {tag && <HStack>{tag}</HStack>}
        {note && (
          <Text type="supporting" color="secondary">
            {note}
          </Text>
        )}
      </VStack>
    </Card>
  )
}

export function Section({ title, link, children }: { title: string; link?: [string, string]; children: ReactNode }) {
  return (
    <Card>
      <VStack gap={4}>
        <HStack hAlign="between" vAlign="center">
          <Heading level={4} accessibilityLevel={3}>
            {title}
          </Heading>
          {link && <Link href={link[1]}>{link[0]}</Link>}
        </HStack>
        {children}
      </VStack>
    </Card>
  )
}
