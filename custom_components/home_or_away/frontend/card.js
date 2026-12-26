// "Home Or Away Diagnostics": the live state of everything the integration uses.
const ENTITY = "sensor.home_or_away";

const TEXT = {
  en: {
    door: "Door", lock: "Lock", heard: "Phone heard", signal: "Signal (unlocks from)",
    silent: "Silent for (gone after)", receiver: "Heard by", receivers: "Bluetooth receivers",
    transmitter: "Phone transmitter", wifi: "Wi-Fi", zone: "In zone",
    leaving: "Leaving time left", lastDoor: "Door last opened", lastReturn: "Last return",
    yes: "yes", no: "no", unused: "not used", never: "never", dry: "dry run",
    connected: "connected", disconnected: "not connected", open: "open", closed: "closed",
    missing: "Home Or Away is not set up.",
    results: {},
  },
  da: {
    door: "Dør", lock: "Lås", heard: "Telefon høres", signal: "Signal (låser op fra)",
    silent: "Stille i (væk efter)", receiver: "Høres af", receivers: "Bluetooth-modtagere",
    transmitter: "Telefonens sender", wifi: "Wi-Fi", zone: "I zonen",
    leaving: "Tid tilbage til at gå", lastDoor: "Dør sidst åbnet", lastReturn: "Sidst kommet hjem",
    yes: "ja", no: "nej", unused: "bruges ikke", never: "aldrig", dry: "testtilstand",
    connected: "forbundet", disconnected: "ikke forbundet", open: "åben", closed: "lukket",
    locked: "låst", unlocked: "ulåst",
    missing: "Home Or Away er ikke sat op.",
    results: {
      "leaving timer started": "nedtælling startet",
      "ignored, phone not heard": "ignoreret, telefonen høres ikke",
      "ignored, already away": "ignoreret, allerede ude",
    },
  },
};

const escape = (value) =>
  String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

class HomeOrAwayDiagnostics extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config;
  }

  getCardSize() {
    return 8;
  }

  set hass(hass) {
    const html = this._render(hass);
    // hass is set on every change anywhere in HA; only redraw when needed.
    if (html !== this._html) {
      this._html = html;
      this.innerHTML = html;
    }
  }

  _render(hass) {
    const t = TEXT[hass.language] || TEXT.en;
    const state = hass.states[this._config.entity || ENTITY];
    if (!state || !state.attributes.doors) {
      return `<ha-card header="Home Or Away"><div class="card-content">${t.missing}</div></ha-card>`;
    }
    const a = state.attributes;
    const or = (value, fallback = "-") => value ?? fallback;
    const word = (value) => t[value] || value;
    const flag = (value, yes, no) => (value == null ? t.unused : value ? yes : no);
    const ago = (time) => {
      if (!time) return t.never;
      const seconds = Math.max(0, (Date.now() - Date.parse(time)) / 1000);
      const [size, unit] =
        seconds < 60 ? [1, "second"] : seconds < 3600 ? [60, "minute"]
        : seconds < 86400 ? [3600, "hour"] : [86400, "day"];
      return new Intl.RelativeTimeFormat(hass.language).format(-Math.floor(seconds / size), unit);
    };
    const result = a.last_door_result;
    const rows = [
      ...Object.entries(a.doors).map(([name, value]) => [`${t.door}: ${name}`, word(value)]),
      [t.lock, a.lock_state == null ? t.unused : word(a.lock_state)],
      [t.heard, a.ble_heard ? t.yes : t.no],
      [t.signal, `${or(a.ble_signal)} dBm (${a.ble_min_signal})`],
      [t.silent, `${or(a.ble_silent_seconds)} s (${a.ble_timeout_seconds})`],
      [t.receiver, or(a.ble_receiver)],
      [t.receivers, a.bluetooth_receivers],
      [t.transmitter, or(a.phone_transmitter)],
      [t.wifi, flag(a.wifi_connected, t.connected, t.disconnected)],
      [t.zone, flag(a.inside_zone, t.yes, t.no)],
      [t.leaving, `${or(a.leaving_seconds_left)} s`],
      [t.lastDoor, result ? `${ago(a.last_door_opened)}: ${t.results[result] || result}` : t.never],
      [t.lastReturn, ago(a.last_unlock)],
    ];
    const title = hass.formatEntityState ? hass.formatEntityState(state) : state.state;
    const body = rows
      .map(([name, value]) =>
        `<tr><td style="padding:3px 12px 3px 0;color:var(--secondary-text-color)">${escape(name)}</td><td>${escape(value)}</td></tr>`)
      .join("");
    return `<ha-card header="Home Or Away"><div class="card-content">
      <div style="font-size:1.6em;margin-bottom:8px">${escape(title)}${a.dry_run ? ` (${t.dry})` : ""}</div>
      <table style="width:100%;border-collapse:collapse">${body}</table></div></ha-card>`;
  }
}

customElements.define("home-or-away-diagnostics", HomeOrAwayDiagnostics);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "home-or-away-diagnostics",
  name: "Home Or Away Diagnostics",
  description: "Live state of doors, lock, phone signal and more.",
});
