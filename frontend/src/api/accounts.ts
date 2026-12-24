import { http } from './http'
import type { Account, LoginSession } from '../types'

export function fetchAccounts() {
  return http.get<Account[]>('/accounts').then((res) => res.data)
}

export function deleteAccount(id: number) {
  return http.delete(`/accounts/${id}`)
}

export function enableAccount(id: number) {
  return http.post(`/accounts/${id}/enable`)
}

export function startQrLogin() {
  return http.post<LoginSession>('/accounts/qr-login').then((res) => res.data)
}

export function fetchQrLogin(sessionId: string) {
  return http.get<LoginSession>(`/accounts/qr-login/${sessionId}`).then((res) => res.data)
}

export function cancelQrLogin(sessionId: string) {
  return http.delete(`/accounts/qr-login/${sessionId}`)
}
