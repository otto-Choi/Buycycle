import { Banner } from '@astryxdesign/core/Banner'
import { Heading } from '@astryxdesign/core/Heading'
import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Text } from '@astryxdesign/core/Text'
import { VStack } from '@astryxdesign/core/VStack'
import type { ReactNode } from 'react'
import type { Info, ModeAmount, OrderView, RebalanceMode } from './api'

export function Page({ title, children }: { title: string; children: ReactNode }) {
  return (
    <VStack gap={4}>
      <Heading level={2}>{title}</Heading>
      {children}
    </VStack>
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

export function Figures({ items }: { items: [string, string][] }) {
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
    <VStack gap={3}>
      <SegmentedControl
        label="방식"
        value={value.mode}
        onChange={mode => onChange({ ...value, mode: mode as RebalanceMode })}
      >
        {info.rebalance_modes.map(option => (
          <SegmentedControlItem key={option.value} value={option.value} label={option.label} />
        ))}
      </SegmentedControl>
      <NumberInput
        label="금액(원)"
        description="매수만은 매수 금액, 매도만은 매도 금액(0이면 넘친 몫만), 매수+매도는 추가 투자(음수면 인출)"
        value={value.amount}
        step={100_000}
        onChange={amount => onChange({ ...value, amount })}
      />
    </VStack>
  )
}
