import type { Schemas } from './api'

type Tone = 'success' | 'warning' | 'error' | 'accent' | 'neutral'

const ORDER_TONES: Record<Schemas['OrderStatus'], Tone> = {
  ordering: 'accent',
  submitted: 'accent',
  partial: 'accent',
  filled: 'success',
  unknown: 'warning',
  rejected: 'error',
  cancelled: 'neutral',
  not_placed: 'neutral',
}

const RESERVATIONS: Record<Schemas['ReservationStatus'], { tone: Tone; isWaiting: boolean }> = {
  scheduled: { tone: 'accent', isWaiting: true },
  plan_sent: { tone: 'accent', isWaiting: true },
  ordering: { tone: 'accent', isWaiting: true },
  done: { tone: 'success', isWaiting: false },
  partial: { tone: 'warning', isWaiting: false },
  failed: { tone: 'error', isWaiting: false },
  cancelled: { tone: 'neutral', isWaiting: false },
}

export const orderTone = (status: Schemas['OrderStatus']): Tone => ORDER_TONES[status]

export const reservationTone = (status: Schemas['ReservationStatus']): Tone => RESERVATIONS[status].tone

export const isWaiting = (status: Schemas['ReservationStatus']) => RESERVATIONS[status].isWaiting
