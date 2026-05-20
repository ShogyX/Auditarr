/**
 * v1.9.x Files-page test fixtures.
 *
 * Shared no-op shapes for the ``filterState`` + ``filterActions``
 * props on ``FilesTable``. The pre-redesign tests instantiated
 * ``perColumnFilters`` etc.; those props are gone — every
 * filterable column now mounts its own popover and reads/writes
 * via these two prop bags. Tests that don't exercise the filter
 * paths can pass these empty fixtures.
 */

import type { FilterActions, FilterState } from "./FilesColumnHeaderFilter";

export const EMPTY_FILTER_STATE: FilterState = {
  libraryId: "",
  activeSevs: new Set(),
  sevsExclude: new Set(),
  activeCodecs: new Set(),
  codecsExclude: new Set(),
  activeContainers: new Set(),
  containersExclude: new Set(),
  categoryInclude: new Set(),
  categoryExclude: new Set(),
  extensionInclude: new Set(),
  extensionExclude: new Set(),
  tagsInclude: new Set(),
  tagsExclude: new Set(),
  rulesInclude: new Set(),
  rulesExclude: new Set(),
  hasSubtitles: undefined,
  resolutionBucket: "",
  filenameSearch: "",
};

const noop = () => {};

export const NOOP_FILTER_ACTIONS: FilterActions = {
  cycleSeverity: noop,
  cycleCodec: noop,
  cycleContainer: noop,
  cycleCategory: noop,
  cycleExtension: noop,
  cycleTag: noop,
  cycleRule: noop,
  setHasSubtitles: noop,
  setResolutionBucket: noop,
  setFilenameSearch: noop,
  clearColumnFilter: noop,
};
