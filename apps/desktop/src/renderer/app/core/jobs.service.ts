import { Injectable, computed, inject, signal } from '@angular/core';
import { jobSchema, type JobDto } from '@ovi/shared-contracts';
import { IpcService } from './ipc.service';

/** Background jobs, kept live by jobs:updated events from the engine. Newest first. */
@Injectable({ providedIn: 'root' })
export class JobsService {
  private readonly ipc = inject(IpcService);
  private readonly state = signal<JobDto[]>([]);
  readonly jobs = this.state.asReadonly();
  readonly active = computed(() => this.state().filter((j) => j.status === 'queued' || j.status === 'running'));

  constructor() {
    this.ipc.on('jobs:updated', (payload) => {
      const r = jobSchema.safeParse(payload);
      if (r.success) this.upsert(r.data);
    });
  }

  async load(projectId?: string): Promise<void> {
    const list = await this.ipc.invoke('jobs:list', projectId ? { projectId, limit: 200 } : { limit: 200 });
    for (const j of [...list].reverse()) this.upsert(j);
  }

  async cancel(id: string): Promise<void> {
    this.upsert(await this.ipc.invoke('jobs:cancel', { id }));
  }

  forProject(projectId: string): JobDto[] {
    return this.state().filter((j) => j.projectId === projectId);
  }

  /** Forget jobs of a deleted project. */
  dropProject(projectId: string): void {
    this.state.update((list) => list.filter((j) => j.projectId !== projectId));
  }

  upsert(job: JobDto): void {
    this.state.update((list) => {
      const i = list.findIndex((j) => j.id === job.id);
      if (i < 0) return [job, ...list];
      const next = list.slice();
      next[i] = job;
      return next;
    });
  }
}
