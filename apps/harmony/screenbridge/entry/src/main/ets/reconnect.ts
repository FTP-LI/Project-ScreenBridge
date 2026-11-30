export type AccessoryAction = 'start' | 'stop' | 'wait';

// At most one open or authorization attempt can own the accessory at a time.
export class AccessoryReconnect {
  private available: boolean = false;
  private active: boolean = false;
  private pending: boolean = false;

  observe(unique: boolean): AccessoryAction {
    if (unique === this.available) { return 'wait'; }
    this.available = unique;
    this.pending = unique;
    if (!unique && this.active) { return 'stop'; }
    return this.claim();
  }

  finish(): AccessoryAction {
    this.active = false;
    return this.claim();
  }

  private claim(): AccessoryAction {
    if (!this.active && this.available && this.pending) {
      this.pending = false;
      this.active = true;
      return 'start';
    }
    return 'wait';
  }
}
