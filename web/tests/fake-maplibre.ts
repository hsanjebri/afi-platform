// A recording stand-in for maplibre-gl: no WebGL, no network. Tests drive it with `fire`.
type Handler = (event: any) => void;

export class FakeSource {
  data: unknown;
  setDataCalls: unknown[] = [];
  constructor(public spec: any) {
    this.data = spec?.data;
  }
  setData(data: unknown): void {
    this.data = data;
    this.setDataCalls.push(data);
  }
}

export class FakeMap {
  loaded = false;
  removed = false;
  sources = new Map<string, FakeSource>();
  layers: any[] = [];
  controls: { control: unknown; position: string | undefined }[] = [];
  fitCalls: { bounds: unknown; options: unknown }[] = [];
  addSourceCalls = 0;
  rotationDisabled = 0;
  touchZoomRotate = {
    disableRotation: (): void => {
      this.rotationDisabled += 1;
    },
  };
  handlers: { event: string; layer: string | null; fn: Handler }[] = [];
  constructor(public options: any) {}
  addControl(control: unknown, position?: string): this {
    this.controls.push({ control, position });
    return this;
  }
  addSource(id: string, spec: any): this {
    this.addSourceCalls += 1;
    this.sources.set(id, new FakeSource(spec));
    return this;
  }
  getSource(id: string): FakeSource | undefined {
    return this.sources.get(id);
  }
  addLayer(layer: any): this {
    this.layers.push(layer);
    return this;
  }
  on(event: string, layerOrFn: string | Handler, fn?: Handler): this {
    if (typeof layerOrFn === "function") this.handlers.push({ event, layer: null, fn: layerOrFn });
    else this.handlers.push({ event, layer: layerOrFn, fn: fn as Handler });
    return this;
  }
  fitBounds(bounds: unknown, options: unknown): this {
    this.fitCalls.push({ bounds, options });
    return this;
  }
  remove(): void {
    this.removed = true;
  }
  /** Calls the handlers of `event`; with `layer`, only those registered on that layer. */
  fire(event: string, payload?: unknown, layer?: string): void {
    if (event === "load") this.loaded = true;
    for (const h of [...this.handlers]) {
      if (h.event === event && h.layer === (layer ?? null)) h.fn(payload);
    }
  }
}

export class FakeMarker {
  lngLat: [number, number] | null = null;
  map: FakeMap | null = null;
  removed = false;
  constructor(public options: any) {}
  setLngLat(lngLat: [number, number]): this {
    this.lngLat = lngLat;
    return this;
  }
  addTo(map: FakeMap): this {
    this.map = map;
    return this;
  }
  remove(): this {
    this.removed = true;
    return this;
  }
}

export class FakeControl {
  constructor(public options?: unknown) {}
}

export function createFakeMaplibre() {
  const maps: FakeMap[] = [];
  const markers: FakeMarker[] = [];
  const setRTLTextPlugin = vi_noop();
  const addProtocol = vi_noop();
  class Map extends FakeMap {
    constructor(options: any) {
      super(options);
      maps.push(this);
    }
  }
  class Marker extends FakeMarker {
    constructor(options: any) {
      super(options);
      markers.push(this);
    }
  }
  class NavigationControl extends FakeControl {}
  class AttributionControl extends FakeControl {}
  const lib = { Map, Marker, NavigationControl, AttributionControl, setRTLTextPlugin, addProtocol };
  return { lib: lib as unknown as typeof import("maplibre-gl"), maps, markers, setRTLTextPlugin, addProtocol };
}

/** A call-recording function (calls are inspected by tests; it must never be invoked). */
function vi_noop() {
  const fn = (...args: unknown[]): void => {
    fn.calls.push(args);
  };
  fn.calls = [] as unknown[][];
  return fn;
}
