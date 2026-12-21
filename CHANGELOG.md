# Changelog

All notable changes to this project are documented here. Versioning follows
`LIBIEC61850_VERSION.REVISION` (see `version.py`).

## 1.6.3.1

Also ships everything listed under 1.6.2.1 below, which was never
published on its own.

### Added
- **Python 3.15 wheels** (cp315), Linux x86_64/aarch64 and Windows.
- `TLSConfig(handshake_timeout_ms=...)`: caps the initial TLS handshake
  (libiec61850 1.6.3+). Non-positive values raise `TLSConfigError`; older
  wheels raise `TLSConfigError` instead of ignoring the setting.

### Changed
- **Upgraded bundled libiec61850 from v1.6.2 to v1.6.3** (pinned at
  852d5ec6). Upstream release is mostly bug and vulnerability fixes: ACSE
  authentication bypass via AARE (LIB61850-693), MMS requests processed
  before association (LIB61850-638), ISO presentation OOB reads
  (LIB61850-684), ObtainFile served without a pending request
  (LIB61850-688) and uninitialized-memory disclosure (LIB61850-686),
  several MMS client response-parser bounds checks, RCB/dataset
  use-after-frees and server report/shutdown races, BER/ASN.1 length and
  integer decoding fixes, R-Session signature-verification bypass
  (LIB61850-680). See upstream's CHANGELOG for the full list.
- New upstream API `TLSConfiguration_setHandshakeTimeout` (initial TLS
  handshake limit, default 10 s) is exposed through the raw bindings.
- Upstream raised the ISO server socket wait timeout from 1 ms to 10 ms
  (less CPU, possibly slightly higher report latency).
- `patches/tls_insecure.patch` rebased onto v1.6.3 (context change only).

- CI actions bumped (checkout 7.0.0, setup-python 6.3.0, upload-artifact
  7.0.1, download-artifact 8.0.1, gh-action-pypi-publish 1.14.0), still
  pinned by SHA; build-system floor `setuptools>=82.0.1`.
- Integration test server now built from libiec61850 v1.6.3 (was v1.6.0).

### Removed
- `patches/goose_receiver_fixes.patch`: both backported fixes (#603
  off-by-one frame-length check, LIB61850-440 OOB read) are part of v1.6.3.
  A new integration test replays exact-size, truncated, empty-APDU and
  oversized GOOSE frames at the real receiver; it fails on an unpatched
  v1.6.2 build and passes on v1.6.3.

### Fixed
- Windows wheels: `IedServer_ignoreClientRequests` was linked to a no-op
  stub (a v1.6.0-era link workaround), so ignoring client requests had no
  effect on Windows. The real libiec61850 implementation is used now.
- `test_double_start_raises` no longer fails without CAP_NET_RAW: a failed
  raw-socket open is detected via `GooseReceiver_isRunning` and skipped.

## 1.6.2.1 (unreleased, included in 1.6.3.1)

### Fixed (code review — third pass: concurrency + type edges)
- **TASE.2 InformationReport use-after-free**: `uninstall_information_report_handler`
  only dropped Python references, freeing the C++ director while the native MMS
  callback stayed installed — the next report dispatched into freed memory. It
  now clears the native handler (`MmsConnection_setInformationReportHandler(…,
  None, None)`) first, and `_cleanup` does the same on disconnect.
- **TASE.2 state-monitor race**: the daemon monitor could call
  `IedConnection_getState` on a handle `_cleanup` had already destroyed (when the
  stop-join timed out). A lock now serializes the monitor's native call against
  the destroy; the state-callback list is snapshotted before iteration.
- **`MMS_UNSIGNED` values >32 bits were truncated**: `mms_value_to_python` decoded
  unsigned with `toUint32` (low 32 bits only), corrupting 64-bit counters; now
  uses `toInt64`. The TASE.2 read path (`_extract_primitive`) had the same 64-bit
  integer/float truncation and returned garbage floats for octet-string/time
  types — it now uses the wide accessors and defers other types to the canonical
  converter.
- **TASE.2 could not write 64-bit integers**: `_create_mms_value` used
  `newIntegerFromInt32` unconditionally (OverflowError beyond ±2³¹); now selects
  int32/int64 by magnitude, matching the MMS client.
- **TASE.2 `PointValue.quality` vocabulary mismatch**: successful reads set
  `quality` to `"VALID"`, but the exported constants and error paths use
  `"GOOD"`/`"INVALID"`, so `pv.quality == QUALITY_GOOD` was never true. Now
  normalized to the GOOD/INVALID vocabulary (detail remains in `pv.flags`).
- **SBO select-expiry used the wall clock**: an NTP/clock step between
  `select_device` and `operate_device` could revive an expired select or expire a
  fresh one — a control-integrity hazard. Now uses `time.monotonic()`.
- Documented that report callbacks run on the receive thread and must not issue
  synchronous requests on the same connection (deadlock).

### Fixed (code review — second pass)
- **GOOSE `set_vlan()` was ignored**: `GoosePublisher_createEx` was called with
  `useVlanTag=False`, so the configured 802.1Q VLAN tag was never emitted and
  frames went out untagged. Now honors `set_vlan()`.
- **Buffered-report / report-decode correctness**: report data-set members that
  are structures (FCD: value+quality+timestamp — very common) decoded to `None`
  because the report path used a private lossy converter; it now uses the
  canonical `mms_value_to_python` (also fixes float64 truncation in reports).
  `Report.timestamp` used local receive time even when the report carried its
  own timestamp (now `ClientReport_getTimestamp`); `ReportEntry.reference` was
  never populated so callers couldn't tell which attribute changed (now
  `ClientReport_getDataReference`); and `Report.buf_overflow` read field
  *presence* (`hasBufOvfl`) instead of the flag *value* (`getBufOvfl`).
- **`direct_operate` broke later SBO on the same reference**: it permanently
  switched the cached `ControlObjectClient` to the direct model, so a subsequent
  `select()` on that ref failed. The model is now restored after the operate.
- **TASE.2 quality was always reported GOOD**: DataFlags is an MMS BIT STRING,
  but `_extract_quality` read it with `MmsValue_toInt32` (returns 0 for a
  bitstring), masking SUSPECT/HELD/NOT_VALID and the source/normal-value bits —
  a monitoring-safety bug. Now uses `MmsValue_getBitStringAsInteger`.
- **Server control-result constants were wrong**: `set_control_handler` installs
  a control handler whose return is a `ControlHandlerResult` (OK=1), but the
  package exported `CONTROL_ACCEPTED=0` (a `CheckHandlerResult` name whose native
  value is -1), so a handler returning it reported the command FAILED. Added
  `CONTROL_RESULT_OK`/`FAILED`/`WAITING`, corrected `CONTROL_ACCEPTED` to -1 and
  `CHECK_OK` accordingly, and fixed the docstring.
- **`FileClient.rename_file` never worked**: it guarded on the non-existent
  `IedConnection_renameFile`, so it always raised "not available". Rewritten to
  use the MMS-layer `MmsConnection_fileRename`.
- **TASE.2 InformationReport MmsValue leak**: libiec61850 transfers ownership of
  the report value to the handler; `_PyInfoReportHandler.trigger` never freed it,
  leaking a full structured value per received report. Now deleted in a finally.
- **Log-query entryID use-after-free (regression from the first pass)**: the new
  deep-free of the journal list released each entry's `entryID` while the parsed
  result still held the raw proxy; the entryID is now cloned.
- **SV publisher `ZeroDivisionError`**: `publish_samples` did `% smp_rate`
  although `smp_rate == 0` is a valid "no rate" config; guarded.
- **TASE.2 1996-edition timestamps ~1000x in the future**: the value is always
  milliseconds (`getUtcTimeInMs`), but the 1996 branch treated it as seconds;
  `_convert_timestamp` now treats its input as ms for every edition.
- **`test_control_access` no longer writes to the device**: it called
  `select_device` (which writes) during a documented passive probe — a hazard on
  a live RTU. It now inspects the variable list read-only.
- **Release-version guard**: `version.py` now rejects a git tag whose
  libiec61850 component disagrees with `LIBIEC61850_VERSION`, so a wheel cannot
  be mislabelled for a libiec61850 version it was not built against.

### Fixed (code review — 40 findings)
- **Native memory leaks / use-after-free**: the `MmsError` cleanup guard checked
  for `MmsError_destroy`, but the binding only exports the upstream-typo'd
  `MmsErrror_destroy` (three r's), so every read/write/identify leaked an
  `MmsError` (MMS + TASE.2). Control `ctlVal` MmsValues, `ClientReportControlBlock`
  handles from `getRCBValues`, `FileDirectoryEntry` filenames, GOOSE dataset
  MmsValues, and the TASE.2 `ClientDataSet` from every dataset read were leaked;
  `uninstall_report_handler` left the native handler installed (UAF on the next
  report). All now freed through the guard contract.
- **APIs that always failed** (mocked tests hid wrong call signatures): MMS log
  queries, MMS and TASE.2 file download, and GOOSE/SV MAC-filtered subscribe
  called binding functions with the wrong arity. Added native helpers
  (`SVSubscriber_createWithDstMac`, `pyWrap_queryLogAfter/ByTime` handling the
  `bool* moreFollows` out-param) and reworked the callers; file download now uses
  the `MmsConnection_downloadFile` helper.
- **Config silently ignored / wrong behavior**: `ServerConfig` (max_connections,
  edition, file service, …) was dropped because `createWithConfig` was
  unreachable and had no `tls` field — added the field and a typemap that allows
  a NULL TLSConfiguration for the `*createWithConfig` functions. The SV publisher
  ignored APPID/VLAN/MAC/smpRate; a default SV APPID of 0 filtered out all
  standard streams (now required); unencodable GOOSE dataset entries were dropped,
  shifting positions (now raise); RCB `purge_buf`/`entry_id` were ignored; a
  `set_listener` after `start()` silently no-op'd; the TASE.2 conformance-block
  bitmasks were bit-reversed; and the server's control handler didn't subclass
  the SWIG director, so control callbacks received no value and their result was
  discarded.
- **Precision / correctness**: FLOAT64 reads and Int64/float writes were truncated
  (now use `MmsValue_toDouble` / `newIntegerFromInt64` / `newDouble`);
  `ClientStatistics.uptime_seconds` crashed on a naive/aware datetime mix while
  connected; an unknown FC string silently resolved to ST (now raises); model
  browsing and open-connection-count errors were masked; `_libload`'s preload
  never matched the auditwheel-mangled library name; and a failed `start()`
  leaked native handles and destroyed the loaded model (blocking restart).

### Changed
- **Upgraded bundled libiec61850 from v1.6.1 to v1.6.2** (upstream security
  release, 2026-07-23). Upstream fixes multiple parser vulnerabilities
  (GHSA-2mcv-r97v-47h5, GHSA-jwf2-xfgw-mqc2, GHSA-jgvw-86xw-hxc2,
  GHSA-v49h-g2wp-wvph, GHSA-f7xm-q62q-22cx, GHSA-7qg8-hm25-rv5v,
  GHSA-7v2x-39mw-2979): NULL derefs and OOB reads/writes in the MMS
  client/server, ACSE/COTP/ISO parsing, SV subscriber, plus a server-side
  use-after-free, double free in ObtainFile, and an infinite loop on
  malformed AARE PDUs. New upstream APIs are exposed through the bindings,
  including runtime TLS reconfiguration (`IedServer_setTLSConfiguration`,
  `IedConnection_setTLSConfiguration`), `IedServer_setRequestTimeout`,
  `IedServer_startGoosePublishing`/`stopGoosePublishing`, and
  `TLSConfiguration_claimOwnership`/`setRenegotiationTimeout`/
  `setMinimumKeyLength`/`setMaxCertificateSize`.
- Upstream removed `IsoConnectionParameters_setTlsConfiguration`
  (TLS configuration is no longer stored in IsoConnectionParameters); the
  symbol is gone from the bindings. Use the `tls=` argument of `MMSClient`
  or `IedConnection_createWithTlsSupport` as before.
- `patches/tls_insecure.patch` rebased onto the reworked v1.6.2 mbedTLS
  layer (`TLSConfig(insecure=True)` behaves as before; the insecure path now
  also clears the cached per-connection certificate verification flags).

### Fixed
- **v1.6.2 ships a GOOSE reception regression** (caught by our GOOSE
  round-trip integration test): an off-by-one in the receiver's frame-length
  check rejects every GOOSE frame whose size is exactly
  `headerLength + length` — i.e. all unpadded frames, which breaks all GOOSE
  reception on loopback and any frame >= 60 bytes on real interfaces.
  Upstream fixed it the day after tagging (#603, commit 6e7a603c) but has not
  released it; `patches/goose_receiver_fixes.patch` backports that fix plus
  the follow-up OOB-read regression fix in parseGoosePayload
  (LIB61850-440, commit fefa7082). The patch is dropped when the next
  upstream release lands.

### Added
- **Server-side connection tracking** (discussion #23). libiec61850 only
  exposes the *number* of open server connections; the connection list is
  private, and its connection-indication callback is unusable from Python for
  same-process client+server setups (the client's blocking connect holds the
  GIL, so the association is rejected). The wrapper now mirrors the connection
  list in a GIL-free C registry (`IedServer_connectionTracking*` bindings,
  public API only: indication handler + peer/local address getters, strings
  copied at connect time) that Python polls:
  - `IedServer.enable_connection_tracking(max_events=256)` — call before
    `start()`; occupies the server's single connection-indication handler slot.
  - `IedServer.get_connections()` → `ConnectionInfo` (peer/local address,
    connect time, live `duration`).
  - `IedServer.poll_connection_events()` → `ConnectionEvent`
    (CONNECTED/DISCONNECTED, timestamp, peer). libiec61850 provides no
    disconnect *reason*, only the fact and time.
  - `examples/18_server_connection_monitoring.py` shows a poll loop; an
    in-process loopback integration test covers the exact same-process
    scenario from the discussion.

## 1.6.1.10

### Added
- **Linux aarch64 wheels** (discussion #22). The Docker wheel build is now
  arch-agnostic: the auditwheel platform tag follows `uname -m`, so building
  under `quay.io/pypa/manylinux_2_28_aarch64` produces honestly tagged
  `cpXY-cpXY-manylinux_2_28_aarch64` wheels. CI builds and tests Linux wheels
  on native `ubuntu-24.04-arm` runners alongside x86_64 (cp39–cp314);
  `check_wheel.py`'s bare-`linux_<arch>` tag guard covers any architecture.

### Fixed — MMS/TLS (follow-ups from the 1.6.1.9 TLS review)
- The `const char* name` NULL/empty typemap was bound globally, so every
  dynamic-model `*_create` function (`IedModel_create`, `DataObject_create`, …)
  rejected empty node names. It is now scoped to `mms_type_spec.h`;
  `getChildSpecificationByName` keeps its NULL guard.
- `connect()` lets `TLSError`/`TLSConfigError` propagate instead of rewrapping
  them as `ConnectionFailedError`, so a certificate/config mistake is
  distinguishable from a network failure.
- `set_min_tls_version`/`set_max_tls_version` are hasattr-guarded with a clear
  "not supported by this wheel" message.

### CI
- Npcap SDK download is cached and retried with backoff (npcap.com
  rate-limits concurrent runner downloads).

## 1.6.1.7

### Fixed — TASE.2 (found by running the examples against a live server)
- **connect() and write always failed.** `IedConnection_connect` /
  `IedConnection_writeObject` return a `(None, error)` tuple in this binding;
  both treated the tuple as the error code, so `(None, 0) != IED_ERROR_OK` was
  always true — every connect raised even on success.
- **read_variable / write_variable used the wrong API.** They called the IEC
  61850 FC-based `IedConnection_readObject`/`writeObject` (which need a
  `FunctionalConstraint`), raising a SWIG `TypeError` on every TASE.2 point
  access. They now use the MMS-layer `MmsConnection_readVariable` /
  `MmsConnection_writeVariable`.
- **create_data_set crashed.** `LinkedList_add(list, python_str)` needs a
  `void*`, not a str. Added binding helpers `LinkedList_addStringCopy` /
  `LinkedList_destroyDeepStringFree` (strdup the member references, free them on
  destroy) and use them.
- LinkedList iteration/cleanup in the discovery/file methods now goes through the
  `mms.utils` guards (NULL-safe `toCharP`, guaranteed `LinkedList_destroy`).

### Fixed — MMS
- **read_dataset error reporting crashed.** On a failed dataset read it called
  `MmsError_toString(mms_error)` with the `MmsError_create()` wrapper instead of
  the enum value from `MmsError_getValue`, raising `TypeError` and masking the
  real error (the download path already had this right).

### Tests
- All 17 example scripts run without a code-level crash (verified against live
  MMS/GOOSE/SV servers; TASE.2 paths reach the server and surface clean protocol
  errors). Raw-binding `test_connection.py` no longer mishandles the connect tuple.

## 1.6.1.6

### Added
- **Sampled Values (IEC 61850-9-2) now works.** The SV L2 API was never wrapped,
  so every `SVPublisher`/`SVSubscriber` raised on `start()`, and the subscriber
  called functions that exist in neither the binding nor libiec61850. Now:
  - `patches/iec61850.i` wraps `sv_publisher.h` + `sv_subscriber.h` with the same
    NULL-safety typemaps / destroy no-ops / create-NULL checks as GOOSE, and
    `%ignore`s the deprecated header aliases (`SampledValuesPublisher_*`,
    `SV_ASDU_*`) that aren't compiled into the library (they caused an
    `undefined symbol` at import).
  - `patches/svHandler.hpp` adds a SWIG director (`SVHandler` +
    `SVSubscriberForPython`) for the callback-based `SVUpdateListener` API, and
    `sv/subscriber.py` is rebuilt around the callback/ASDU model.
  - Verified with a Docker `--cap-add=NET_RAW` publish→subscribe round-trip that
    asserts the decoded INT32 samples match what was published.

### Fixed
- **SV publisher wrote garbage samples.** `SVPublisher_ASDU_setINT32` is keyed by
  the entry's **byte offset** (as returned by `addINT32`), but the wrapper passed
  the entry **index** (0, 1, 2, …) — misaligned, overlapping writes. It now uses
  the offsets returned by `addINT32`.

## 1.6.1.5

### Fixed
- **GOOSE publisher crash (issue #20).** `GoosePublisher.start()` item-assigned
  `CommParameters.dstAddress` — a SWIG `uint8_t[6]` that has no item assignment
  — raising `TypeError` and making GOOSE publishing unusable. Now uses the
  `CommParameters_setDstAddress` helper.
- **GOOSE subscriber never returned values.** Two bugs: `trigger()` counted
  data-set entries with the non-existent `GooseSubscriber_getNumberOfDataSetEntries`
  (`AttributeError` swallowed → count 0; now `MmsValue_getArraySize`), and
  `start()` passed a zero-length template to `GooseSubscriber_create`, which made
  libiec61850 overflow (`getParseError()==4`) on the received `allData` so nothing
  decoded. It now passes NULL data-set values so libiec61850 auto-builds the data
  set from each frame; values round-trip correctly.
- **More calls to binding functions that don't exist** (same class as the two
  above), found by a new contract test and fixed: `MMSClient.get_data_attributes`
  used a phantom ACSI class and always returned `[]` (now uses
  `IedConnection_getDataDirectory`); the TASE.2 `get_server_identity` called the
  non-existent `IedConnection_identify` (now the MMS Identify service);
  `GoCBClient` and the TASE.2 connection called `IedConnection_getLogicalNodeList`
  (now `IedConnection_getLogicalDeviceDirectory`); reporting used
  `ClientReportControlBlock_getDataSetName`/`_setDataSetName` (now `…Reference`)
  and a misspelled `ClientReport_getMoreSegementsFollow`; the GOOSE subscriber
  used `GooseSubscriber_needsCommissioning` (now `…needsCommission`).

### Tests
- Docker-based GOOSE publish→subscribe round-trip (publisher + subscriber in one
  `--cap-add=NET_RAW` container), so raw-socket coverage needs no host privileges.
- New static contract test (`tests/test_binding_contract.py`): AST-scans the
  wrappers and fails if any call a binding function absent from
  `tests/_binding_symbols.txt` (unless `hasattr`-guarded or allowlisted) — the
  guardrail for the whole "phantom function" bug class. Runs without the native
  extension. (SV and the TLS cert path are allowlisted as known-unsupported.)
- The Docker GOOSE round-trip now verifies decoded data-set values and
  `parse_error==0`, not just frame delivery.

## 1.6.1.4

### Fixed — MMS client (high-level `MMSClient`)
- **`write_value()` can now write any functional constraint.** It gained an
  optional `fc` parameter (an `int`, a two-letter string like `"SP"`/`"CO"`, or
  a trailing `[FC]` reference suffix), mirroring `read_value()`. It was
  previously hardcoded to `FC_ST`, so it could not write setpoints (SP),
  controls (CO), etc. — every real write target failed on a conformant server.
- **`write_value()` return handling.** `IedConnection_writeObject` returns a
  `(value, error)` tuple in this binding; the old code compared the tuple to a
  scalar and raised `WriteError` even on a *successful* write. It now unpacks
  the result correctly.
- **`get_server_identity()` now returns the real identity.** It called the
  non-existent `IedConnection_identify` and always returned an empty
  `ServerIdentity`; it now uses the MMS-layer Identify service
  (`IedConnection_getMmsConnection` + `MmsConnection_identify`).
- **`read_value()` no longer loses information.** It now uses the full
  `mms_value_to_python` converter: `MMS_DATA_ACCESS_ERROR` maps to `None`
  (so a failed/not-applicable read is detectable via `is None`) and structures
  become dicts, matching `read_dataset()`. The old converter returned a truthy
  `"<MmsValue type=N>"` placeholder for those cases.

### Fixed — native SWIG layer (`patches/iec61850.i`)
- **`*_destroy(None)` / `MmsValue_delete(None)` are now safe no-ops**, as the
  code always intended. The opaque-pointer NULL-check typemap previously fired
  before the destroy no-op `%exception`, turning `destroy(None)` into a
  `ValueError`. The check is now skipped for `*_destroy` functions (via
  `$symname`).
- **`GooseSubscriber_create(ref, None)` accepts a NULL dataset.** The
  `MmsValue*` NULL-check no longer rejects the optional `dataSetValues`
  argument (NULL means "auto-create the dataset").

### Tests & tooling
- Added a faithful fake binding for unit tests (`tests/support.py` +
  `tests/_binding_symbols.txt`): a `spec`'d mock built from a snapshot of the
  real binding symbols, so a test referencing a function that does not exist
  (e.g. `IedConnection_identify`) fails in the test, and tuple return shapes are
  honoured. New `tests/test_mms_faithful.py` locks the fixes above.
- `tests/conftest.py`: a mock-safe native guard (Mock arguments short-circuit
  instead of wedging the SWIG typemap at GC) and a collection hook that skips
  the SWIG-director crash-path tests when the native extension is importable —
  so the unit suite (mocked, no extension) and integration suite (real
  extension) can coexist without hanging.
- Vendored `tests/integration/data/model.cfg` so the in-process `IedServer`
  loopback integration tests run on a plain checkout (no libiec61850 source
  tree required).
- Migrated stale `*_raises_without_library` tests to gate on the real
  `_libload.have_library()` check rather than the no-op `_HAS_IEC61850` flag,
  and re-synced `test_server.py` mocks to the current model-loading /
  `IedServer_create` code paths.

### Known notes
- A benign `swig/python detected a memory leak of type 'EthernetSocket *', no
  destructor found.` message may print to stderr during GOOSE/SV receiver
  tests. SWIG has no destructor bound for the standalone `EthernetSocket`
  proxy; the socket is owned and freed by its `GooseReceiver`, so this is not a
  functional leak in the Python wrappers.

## 1.6.1.3 and earlier

See git history; per-CPython manylinux wheels and packaging fixes (issue #15).
