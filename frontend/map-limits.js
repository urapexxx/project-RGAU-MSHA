/* Keep the satellite viewport inside the locally available image. */
export function containSatellite(map, bounds) {
  const area = L.latLngBounds(bounds);
  map.options.maxBoundsViscosity = 1;
  map.setMaxBounds(area);
  const resize = () => {
    const min = Math.min(
      map.getMaxZoom(),
      Math.ceil(map.getBoundsZoom(area, true)),
    );
    map.setMinZoom(min);
    if (map.getZoom() < min) map.setZoom(min);
    map.panInsideBounds(area, { animate: false });
  };
  resize();
  map.on("resize", resize);
}
