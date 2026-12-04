import { Injectable, inject } from '@angular/core';
import { MatSnackBar } from '@angular/material/snack-bar';

@Injectable({ providedIn: 'root' })
export class NotificationService {
  private readonly snack = inject(MatSnackBar);

  success(message: string): void {
    this.snack.open(message, undefined, { duration: 3000, panelClass: 'ovi-snack-success' });
  }

  error(message: string): void {
    this.snack.open(message, 'OK', { duration: 8000, panelClass: 'ovi-snack-error' });
  }
}
