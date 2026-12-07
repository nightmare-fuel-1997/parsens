export interface PendingStaffAuth {
  identifier: string;
  secret: string;
  enrolled?: boolean;
}

let pending: PendingStaffAuth | null = null;

export function setPendingStaffAuth(data: PendingStaffAuth): void {
  pending = data;
}

export function peekPendingStaffAuth(): PendingStaffAuth | null {
  return pending;
}

export function clearPendingStaffAuth(): void {
  pending = null;
}
