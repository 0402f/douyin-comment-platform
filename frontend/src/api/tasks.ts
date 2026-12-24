import { http } from './http'
import type {
  PageResult,
  TaskAction,
  TaskCreatePayload,
  TaskDeleteResult,
  TaskDetail,
  TaskItem,
  TaskListQuery
} from '../types'

export function fetchTasks(params: TaskListQuery) {
  return http.get<PageResult<TaskItem>>('/tasks', { params }).then((res) => res.data)
}

export function createTask(payload: TaskCreatePayload) {
  return http.post<TaskItem>('/tasks', payload).then((res) => res.data)
}

export function fetchTaskDetail(id: number | string) {
  return http.get<TaskDetail>(`/tasks/${id}`).then((res) => res.data)
}

export function runTaskAction(id: number | string, action: TaskAction) {
  return http.post<TaskItem>(`/tasks/${id}/actions`, { action }).then((res) => res.data)
}

export function deleteTask(id: number | string) {
  return http.delete<TaskDeleteResult>(`/tasks/${id}`).then((res) => res.data)
}
