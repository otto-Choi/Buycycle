type Tone = 'success' | 'warning' | 'error' | 'accent' | 'neutral'

const ORDER_TONES: Record<string, Tone> = {
  ordering: 'accent',
  submitted: 'accent',
  partial: 'accent',
  filled: 'success',
  unknown: 'warning',
  rejected: 'error',
  cancelled: 'neutral',
  not_placed: 'neutral',
}

const RESERVATION_TONES: Record<string, Tone> = {
  scheduled: 'accent',
  plan_sent: 'accent',
  ordering: 'accent',
  done: 'success',
  partial: 'warning',
  failed: 'error',
  cancelled: 'neutral',
}

export const orderTone = (status: string): Tone => ORDER_TONES[status] ?? 'neutral'

export const reservationTone = (status: string): Tone => RESERVATION_TONES[status] ?? 'neutral'

export const isWaiting = (status: string) => ['scheduled', 'plan_sent', 'ordering'].includes(status)
