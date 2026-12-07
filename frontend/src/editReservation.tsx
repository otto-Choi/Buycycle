import { Button } from '@astryxdesign/core/Button'
import type { ISODateString } from '@astryxdesign/core/Calendar'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Dialog, DialogHeader } from '@astryxdesign/core/Dialog'
import { HStack } from '@astryxdesign/core/HStack'
import { useToast } from '@astryxdesign/core/Toast'
import { VStack } from '@astryxdesign/core/VStack'
import { useState } from 'react'
import { api, call, requestAmount, useAction, type Info, type Schemas } from './api'
import { ErrorBanner, ModeAmountFields, Note } from './parts'

type Reservation = Schemas['ReservationView']

export const EDIT_TEXT = '수정'

export function EditReservation({ info, reservation, onDone }: { info: Info; reservation: Reservation; onDone: (saved: boolean) => void }) {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [input, setInput] = useState({ mode: reservation.mode, amount: reservation.amount ?? 0 })
  const [tradeDate, setTradeDate] = useState<ISODateString | undefined>(reservation.trade_date as ISODateString)

  async function save() {
    const params = { path: { reservation_id: reservation.id } }
    const body = { mode: input.mode, amount: requestAmount(input), trade_date: tradeDate ?? null }
    const reply = await run('save', () => call(api.PUT('/api/reservations/{reservation_id}', { params, body })))
    if (reply) {
      showToast({ body: reply.description })
      onDone(true)
    }
  }

  return (
    <Dialog isOpen onOpenChange={() => onDone(false)} purpose="form" width={480} padding={4}>
      <DialogHeader title={`예약 ${reservation.id}번 수정`} onOpenChange={() => onDone(false)} />
      <VStack gap={4}>
        <Note>수정하면 상태가 예약됨으로 돌아가 계획 알림을 다시 보낸 뒤 주문합니다.{reservation.monthly && ' 정기 예약은 매수만 방식으로 그 달 안에서만 옮길 수 있습니다.'}</Note>
        <ModeAmountFields info={info} value={input} onChange={setInput} />
        <DateInput label="거래일" placeholder="비우면 다음 영업일" format="system_date" value={tradeDate} onChange={setTradeDate} hasClear />
        <ErrorBanner message={error} />
        <HStack gap={2} hAlign="end">
          <Button label="닫기" onClick={() => onDone(false)} />
          <Button label="저장" variant="primary" isLoading={running === 'save'} onClick={save} />
        </HStack>
      </VStack>
    </Dialog>
  )
}
