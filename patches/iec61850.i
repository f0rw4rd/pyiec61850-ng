/* File : iec61850.i */
%module(directors="1") pyiec61850
%ignore ControlObjectClient_setTestMode(ControlObjectClient self);
%ignore CDA_OperBoolean(ModelNode* parent, bool isTImeActivated);
%ignore LogicalNode_hasBufferedReports(LogicalNode* node);
%ignore LogicalNode_hasUnbufferedReports(LogicalNode* node);
%ignore MmsConnection_setIsoConnectionParameters(MmsConnection self, IsoConnectionParameters* params);
%include "stdint.i"

/* PAL_API is the HAL export macro (hal_base.h). SWIG does not follow nested
 * #includes, so define it away before parsing tls_config.h. */
#define PAL_API

/* Every wheel build vendors mbedTLS (Dockerfile / build-wheel.yml), so the C
 * library is compiled with -DCONFIG_MMS_SUPPORT_TLS=1. SWIG does not see that
 * cmake definition; without this the #ifndef fallback in
 * iso_connection_parameters.h wraps the constant as 0 and the Python module
 * misreports TLS as unsupported (discussion #21). */
#define CONFIG_MMS_SUPPORT_TLS 1

%{
#include <iec61850_client.h>
#include <iec61850_model.h>
#include <iec61850_server.h>
#include <tls_config.h>
#include <mms_type_spec.h>
ModelNode* toModelNode(LogicalNode * ln)
{
    return (ModelNode*) ln;
}
ModelNode* toModelNode(DataObject * DO)
{
    return (ModelNode*) DO;
}
char* toCharP(void * v)
{
    return (char *) v;
}
FileDirectoryEntry toFileDirectoryEntry(void* data)
{
    return (FileDirectoryEntry) data;
}
MmsError* MmsError_create()
{
    MmsError* error = (MmsError*) malloc(sizeof(MmsError));
    if (error != NULL)
        *error = MMS_ERROR_NONE;
    return error;
}

int MmsError_getValue(MmsError* self)
{
    if (self == NULL)
        return -1;
    return (int)*self;
}

void MmsErrror_destroy(MmsError* error) {
    free(error);
}

typedef struct {
    FILE* file;
    bool error;
} FileDownloadContext;

void
fileReadHandler(void* parameter, int32_t frsmId, uint8_t* buffer, uint32_t bytesReceived)
{
    FileDownloadContext* context = (FileDownloadContext*) parameter;
    if (context && context->file) {
        size_t bytesWritten = fwrite(buffer, 1, bytesReceived, context->file);
        if (bytesWritten != bytesReceived) {
            context->error = true;
        }
    }
}

bool MmsConnection_downloadFile(MmsConnection connection, MmsError* mmsError, const char* remoteFilePath, const char* localFilePath)
{
    if (connection == NULL || mmsError == NULL || remoteFilePath == NULL || localFilePath == NULL) {
        if (mmsError)
            *mmsError = MMS_ERROR_INVALID_ARGUMENTS;
        return false;
    }

    bool success = false;
    uint32_t fileSize = 0;
    uint64_t lastModified = 0;
    int32_t frsmId = -1;
    FileDownloadContext context = {NULL, false};

    context.file = fopen(localFilePath, "wb");
    if (context.file == NULL) {
        *mmsError = MMS_ERROR_FILE_OTHER;
        return false;
    }

    frsmId = MmsConnection_fileOpen(connection, mmsError, remoteFilePath, 0, &fileSize, &lastModified);
    if (frsmId < 0 || *mmsError != MMS_ERROR_NONE) {
        fclose(context.file);
        return false;
    }

    bool moreFollows = true;
    while (moreFollows && !context.error) {
        moreFollows = MmsConnection_fileRead(connection, mmsError, frsmId, fileReadHandler, &context);
        if (*mmsError != MMS_ERROR_NONE) {
            context.error = true;
        }
    }

    MmsConnection_fileClose(connection, mmsError, frsmId);
    fclose(context.file);

    success = !context.error && (*mmsError == MMS_ERROR_NONE);
    if (!success) {
        remove(localFilePath);
    }
    return success;
}

DataAttribute* toDataAttribute(DataObject * DO)
{ return (DataAttribute*)DO;}
DataAttribute* toDataAttribute(ModelNode * MN)
{ return (DataAttribute*)MN;}
DataObject* toDataObject(ModelNode * MN)
{ return (DataObject*)MN;}
%}
// Custom typemap for IedClientError* that properly returns (result, error) tuples
%typemap(in, numinputs=0) IedClientError* error (IedClientError temp) {
    temp = IED_ERROR_OK;
    $1 = &temp;
}

%typemap(argout) IedClientError* error {
    // Create a tuple (original_result, error_code)
    PyObject *error_obj = PyLong_FromLong((long)*$1);
    PyObject *old_result = $result;
    
    $result = PyTuple_New(2);
    PyTuple_SetItem($result, 0, old_result);
    PyTuple_SetItem($result, 1, error_obj);
}

%include "cstring.i"
%cstring_bounded_output(char *buffer, 1024);

/* ================================================================
 * NULL-safety typemaps - systematic protection against segfaults
 * These must appear BEFORE the %include directives for the headers
 * they protect so that SWIG applies them during wrapper generation.
 * ================================================================ */

/* --- 1. Opaque pointer NULL checks ---
 * Raise ValueError when any function receives a NULL opaque handle.
 * These types are all typedef'd as pointers (e.g. typedef struct sX* X)
 * so the typemap target matches the typedef name directly. */

/* The "$symname" guard skips the NULL check for the *_destroy functions, whose
 * matching `%exception ..._destroy { if (arg1) $action }` blocks below make a
 * NULL handle a safe no-op (free(NULL) semantics). Without the guard the check
 * typemap fires first and turns destroy(None) into a ValueError, defeating the
 * no-op intent. SWIG substitutes $symname with the wrapped function name. */

%typemap(check) IedConnection {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "IedConnection is NULL");
    }
}

%typemap(check) MmsConnection {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "MmsConnection is NULL");
    }
}

%typemap(check) GooseSubscriber {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "GooseSubscriber is NULL");
    }
}

%typemap(check) GooseReceiver {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "GooseReceiver is NULL");
    }
}

%typemap(check) GoosePublisher {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "GoosePublisher is NULL");
    }
}

%typemap(check) LinkedList {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "LinkedList is NULL");
    }
}

%typemap(check) ControlObjectClient {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "ControlObjectClient is NULL");
    }
}

%typemap(check) ClientReportControlBlock {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "ClientReportControlBlock is NULL");
    }
}

%typemap(check) ClientDataSet {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "ClientDataSet is NULL");
    }
}

%typemap(check) ClientGooseControlBlock {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "ClientGooseControlBlock is NULL");
    }
}

/* MmsValue_delete(NULL) is a no-op (see %exception below). GooseSubscriber_create
 * accepts a NULL dataSetValues (means "auto-create the dataset"), so NULL is a
 * valid argument there and must not be rejected. */
%typemap(check) MmsValue* {
    if (!$1
        && strcmp("$symname", "MmsValue_delete") != 0
        && strcmp("$symname", "GooseSubscriber_create") != 0) {
        SWIG_exception_fail(SWIG_ValueError, "MmsValue is NULL");
    }
}

%typemap(check) const MmsValue* {
    if (!$1) {
        SWIG_exception_fail(SWIG_ValueError, "MmsValue is NULL");
    }
}

/* NULL TLSConfiguration is legal in C for the *createWithConfig functions
 * (means "plaintext server/connection"); rejecting it forced ServerConfig to
 * be dropped entirely, since applying an IedServerConfig requires the
 * createWithConfig path. Allow NULL there while still guarding elsewhere. */
%typemap(check) TLSConfiguration {
    if (!$1
        && strstr("$symname", "_destroy") == NULL
        && strstr("$symname", "createWithConfig") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "TLSConfiguration is NULL");
    }
}

%typemap(check) MmsVariableSpecification* {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "MmsVariableSpecification is NULL");
    }
}

/* Sampled Values opaque handles (same $symname destroy-guard as GOOSE). */
%typemap(check) SVReceiver {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "SVReceiver is NULL");
    }
}

%typemap(check) SVSubscriber {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "SVSubscriber is NULL");
    }
}

%typemap(check) SVSubscriber_ASDU {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "SVSubscriber_ASDU is NULL");
    }
}

%typemap(check) SVPublisher {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "SVPublisher is NULL");
    }
}

%typemap(check) SVPublisher_ASDU {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
        SWIG_exception_fail(SWIG_ValueError, "SVPublisher_ASDU is NULL");
    }
}

/* --- 2. String parameter NULL/empty checks ---
 * Identifiers, paths, hostnames etc. that must not be NULL or empty. */

%typemap(check) const char* hostname {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "hostname must not be empty or NULL");
    }
}

%typemap(check) const char* serverName {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "serverName must not be empty or NULL");
    }
}

%typemap(check) const char* objectReference {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "objectReference must not be empty or NULL");
    }
}

%typemap(check) const char* dataAttributeReference {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "dataAttributeReference must not be empty or NULL");
    }
}

%typemap(check) const char* dataSetReference {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "dataSetReference must not be empty or NULL");
    }
}

%typemap(check) const char* rcbReference {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "rcbReference must not be empty or NULL");
    }
}

%typemap(check) const char* interfaceId {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "interfaceId must not be empty or NULL");
    }
}

%typemap(check) const char* fileName {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "fileName must not be empty or NULL");
    }
}

%typemap(check) const char* directoryName {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "directoryName must not be empty or NULL");
    }
}

%typemap(check) char* goCbRef {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "goCBRef must not be empty or NULL");
    }
}

/* Certificate/key/CRL paths (tls_config.h), config files (ConfigFileParser,
 * MmsConnection file services). */
%typemap(check) const char* filename {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "filename must not be empty or NULL");
    }
}

/* NOTE: MmsVariableSpecification_getChildSpecificationByName takes a
 * `const char* name` (strcmp on NULL segfaults) that also needs this guard,
 * but `name` is a very common parameter (every iec61850_dynamic_model.h
 * *_create function uses it), so the typemap is scoped to the
 * mms_type_spec.h include below via %clear rather than declared globally
 * here. */

/* Child lookup paths in mms_type_spec.h. */
%typemap(check) const char* childId {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "childId must not be empty or NULL");
    }
}

%typemap(check) const char* nameId {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "nameId must not be empty or NULL");
    }
}

/* --- 3. Safe _destroy functions ---
 * Make destroy/delete calls no-op on NULL instead of segfaulting. */

%exception IedConnection_destroy {
    if (arg1) { $action }
}

%exception MmsConnection_destroy {
    if (arg1) { $action }
}

%exception GooseSubscriber_destroy {
    if (arg1) { $action }
}

%exception GooseReceiver_destroy {
    if (arg1) { $action }
}

%exception GoosePublisher_destroy {
    if (arg1) { $action }
}

%exception LinkedList_destroy {
    if (arg1) { $action }
}

%exception LinkedList_destroyDeep {
    if (arg1) { $action }
}

%exception LinkedList_destroyStatic {
    if (arg1) { $action }
}

%exception ControlObjectClient_destroy {
    if (arg1) { $action }
}

%exception ClientReportControlBlock_destroy {
    if (arg1) { $action }
}

%exception ClientDataSet_destroy {
    if (arg1) { $action }
}

%exception MmsValue_delete {
    if (arg1) { $action }
}

%exception ClientGooseControlBlock_destroy {
    if (arg1) { $action }
}

%exception SVPublisher_destroy {
    if (arg1) { $action }
}

%exception SVReceiver_destroy {
    if (arg1) { $action }
}

%exception SVSubscriber_destroy {
    if (arg1) { $action }
}

%exception TLSConfiguration_destroy {
    if (arg1) { $action }
}

%exception MmsVariableSpecification_destroy {
    if (arg1) { $action }
}

/* --- 4. _create function return-NULL checks ---
 * Raise RuntimeError if allocation/creation fails and returns NULL. */

%exception IedConnection_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "IedConnection_create returned NULL");
        SWIG_fail;
    }
}

%exception MmsConnection_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "MmsConnection_create returned NULL");
        SWIG_fail;
    }
}

%exception GooseReceiver_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "GooseReceiver_create returned NULL");
        SWIG_fail;
    }
}

%exception LinkedList_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "LinkedList_create returned NULL");
        SWIG_fail;
    }
}

%exception ControlObjectClient_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "ControlObjectClient_create returned NULL");
        SWIG_fail;
    }
}

%exception ClientReportControlBlock_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "ClientReportControlBlock_create returned NULL");
        SWIG_fail;
    }
}

%exception ClientGooseControlBlock_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "ClientGooseControlBlock_create returned NULL");
        SWIG_fail;
    }
}

%exception SVReceiver_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "SVReceiver_create returned NULL");
        SWIG_fail;
    }
}

%exception SVSubscriber_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "SVSubscriber_create returned NULL");
        SWIG_fail;
    }
}

%exception SVPublisher_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "SVPublisher_create returned NULL");
        SWIG_fail;
    }
}

%exception TLSConfiguration_create {
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError, "TLSConfiguration_create returned NULL");
        SWIG_fail;
    }
}

/* ================================================================
 * End of NULL-safety typemaps
 * ================================================================ */

%include "libiec61850_common_api.h"

/* --- TLS configuration (tls_config.h) ---
 * The event-handler callback is a raw C function pointer with no director
 * glue, and TLSConnection objects are only reachable from inside that
 * callback, so both are unusable from Python. The from-buffer certificate
 * variants take (uint8_t*, int) pairs that SWIG cannot fill from Python
 * without dedicated typemaps; use the *FromFile variants instead. */
%ignore TLSConfiguration_setEventHandler;
%ignore TLSConnection_getPeerAddress;
%ignore TLSConnection_getPeerCertificate;
%ignore TLSConnection_getTLSVersion;
%ignore TLSConfiguration_setOwnCertificate;
%ignore TLSConfiguration_setOwnKey;
%ignore TLSConfiguration_addAllowedCertificate;
%ignore TLSConfiguration_addCACertificate;
%ignore TLSConfiguration_addCRL;
%include "tls_config.h"

%include "iec61850_client.h"
%include "iso_connection_parameters.h"
%include "mms_client_connection.h"
%include "iso_connection_parameters.h"
%include "iec61850_common.h"
%include "mms_value.h"
%include "mms_common.h"

/* --- MMS type specifications (mms_type_spec.h) ---
 * Wraps the result of IedConnection_getVariableSpecification /
 * MmsConnection_getVariableAccessAttributes, which was previously an opaque,
 * un-freeable pointer (guaranteed leak). NOTE: only the top-level
 * specification is owned by the caller; child specifications returned by
 * getChildSpecificationByName/ByIndex/getArrayElementSpecification and the
 * MmsValue from getChildValue are internal references and must NOT be
 * destroyed/deleted. */

/* Return the looked-up structure-element index as a second tuple element
 * (spec, index); index is -1 when the element was not found. */
%typemap(in, numinputs=0) int* index (int temp) {
    temp = -1;
    $1 = &temp;
}

%typemap(argout) int* index {
    PyObject *index_obj = PyLong_FromLong((long)*$1);
    PyObject *old_result = $result;

    $result = PyTuple_New(2);
    PyTuple_SetItem($result, 0, old_result);
    PyTuple_SetItem($result, 1, index_obj);
}

/* NULL/empty guard for getChildSpecificationByName's `name`, scoped to this
 * header only (see note in the string-checks section). */
%typemap(check) const char* name {
    if (!$1 || strlen($1) == 0) {
        SWIG_exception_fail(SWIG_ValueError, "name must not be empty or NULL");
    }
}

%include "mms_type_spec.h"

/* Scope the (spec, index) and `name` typemaps to mms_type_spec.h only, so
 * later headers (e.g. iec61850_dynamic_model.h's *_create functions, which
 * also take `const char* name`) keep normal semantics. */
%clear int* index;
%clear const char* name;
%include "iec61850_model.h"
%include "iec61850_server.h"
%include "iec61850_dynamic_model.h"
%include "iec61850_cdc.h"
%include "linked_list.h"
%include "iec61850_config_file_parser.h"

/* User-defined data types, also used: */
typedef uint64_t msSinceEpoch;
typedef uint64_t nsSinceEpoch;

ModelNode* toModelNode(LogicalNode *);
ModelNode* toModelNode(DataObject *);
bool MmsConnection_downloadFile(MmsConnection connection, MmsError* mmsError, const char* remoteFilePath, const char* localFilePath);
FileDirectoryEntry toFileDirectoryEntry(void*);
MmsError* MmsError_create();
void MmsErrror_destroy(MmsError* error);
int MmsError_getValue(MmsError* self);
void fileReadHandler(void* parameter, int32_t frsmId, uint8_t* buffer, uint32_t bytesReceived);
DataAttribute* toDataAttribute(DataObject *);
DataAttribute* toDataAttribute(ModelNode *);
DataObject* toDataObject(ModelNode *);
char* toCharP(void *);

/* ================================================================
 * Server-side connection tracking (discussion #23)
 *
 * libiec61850 only exposes the number of open server connections
 * (IedServer_getNumberOfOpenConnections); the connection list itself is
 * private. This registry uses the public connection-indication handler to
 * mirror that list on the wrapper side so Python can poll it.
 *
 * The handler is pure C and never touches the GIL, so it works even when a
 * client's blocking IedConnection_connect runs in the same process (a Python
 * callback would deadlock there and the association would be rejected).
 *
 * Peer/local address strings are copied at connect time; the ClientConnection
 * pointer is kept only as an opaque match key for the disconnect callback and
 * is never dereferenced outside the handler, so no claimOwnership/release
 * lifetime management is needed.
 *
 * Lifecycle contract (enforced, not just documented): enable/disable are
 * refused while the server is running. The global registry list is only
 * mutated from Python with the GIL held and the server stopped; the handler
 * reaches its registry via the handler parameter, never via the list.
 * ================================================================ */
%{
#include <hal_thread.h>
#include <hal_time.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct sConnTrackEntry {
    uint32_t connId;
    uint64_t connectedAtMs;
    char* peer;
    char* local;
    void* key;                /* ClientConnection pointer, opaque match key only */
    struct sConnTrackEntry* next;
} ConnTrackEntry;

typedef struct {
    uint32_t connId;
    int connected;            /* 1 = connect, 0 = disconnect */
    uint64_t timeMs;
    char* peer;
} ConnTrackEvent;

typedef struct sConnTrackRegistry {
    IedServer server;
    Semaphore lock;
    ConnTrackEntry* entries;  /* open connections, newest first */
    ConnTrackEvent* events;   /* ring buffer, drop-oldest */
    int maxEvents;
    int evHead;               /* index of oldest event */
    int evCount;
    uint32_t nextConnId;
    struct sConnTrackRegistry* next;
} ConnTrackRegistry;

static ConnTrackRegistry* g_connTrackRegistries = NULL;

/* Portable strdup with NULL -> "" (MSVC deprecates strdup, C4996). */
static char* connTrack_copyString(const char* s)
{
    size_t n;
    char* copy;
    if (s == NULL)
        s = "";
    n = strlen(s) + 1;
    copy = (char*) malloc(n);
    if (copy != NULL)
        memcpy(copy, s, n);
    return copy;
}

static ConnTrackRegistry* connTrack_find(IedServer server)
{
    ConnTrackRegistry* reg = g_connTrackRegistries;
    while (reg != NULL && reg->server != server)
        reg = reg->next;
    return reg;
}

/* Caller holds reg->lock. */
static void connTrack_pushEvent(ConnTrackRegistry* reg, uint32_t connId, int connected,
                                uint64_t timeMs, const char* peer)
{
    ConnTrackEvent* ev;
    if (reg->maxEvents <= 0)
        return;
    if (reg->evCount == reg->maxEvents) {
        ev = &reg->events[reg->evHead];
        free(ev->peer);
        ev->peer = NULL;
        reg->evHead = (reg->evHead + 1) % reg->maxEvents;
        reg->evCount--;
    }
    ev = &reg->events[(reg->evHead + reg->evCount) % reg->maxEvents];
    ev->connId = connId;
    ev->connected = connected;
    ev->timeMs = timeMs;
    ev->peer = connTrack_copyString(peer);
    reg->evCount++;
}

static void connTrack_indicationHandler(IedServer server, ClientConnection connection,
                                        bool connected, void* parameter)
{
    ConnTrackRegistry* reg = (ConnTrackRegistry*) parameter;
    uint64_t now;
    (void) server;
    if (reg == NULL)
        return;
    now = Hal_getTimeInMs();
    Semaphore_wait(reg->lock);
    if (connected) {
        ConnTrackEntry* entry = (ConnTrackEntry*) calloc(1, sizeof(ConnTrackEntry));
        if (entry != NULL) {
            entry->connId = reg->nextConnId++;
            entry->connectedAtMs = now;
            entry->peer = connTrack_copyString(ClientConnection_getPeerAddress(connection));
            entry->local = connTrack_copyString(ClientConnection_getLocalAddress(connection));
            entry->key = (void*) connection;
            entry->next = reg->entries;
            reg->entries = entry;
            connTrack_pushEvent(reg, entry->connId, 1, now, entry->peer);
        }
    } else {
        ConnTrackEntry** link = &reg->entries;
        while (*link != NULL && (*link)->key != (void*) connection)
            link = &(*link)->next;
        if (*link != NULL) {
            ConnTrackEntry* entry = *link;
            *link = entry->next;
            connTrack_pushEvent(reg, entry->connId, 0, now, entry->peer);
            free(entry->peer);
            free(entry->local);
            free(entry);
        }
    }
    Semaphore_post(reg->lock);
}

bool IedServer_connectionTrackingEnable(IedServer self, int maxEvents)
{
    ConnTrackRegistry* reg;
    if (self == NULL || IedServer_isRunning(self))
        return false;
    if (connTrack_find(self) != NULL)
        return true;   /* already enabled */
    if (maxEvents < 0)
        maxEvents = 0;
    if (maxEvents > 65536)
        maxEvents = 65536;
    reg = (ConnTrackRegistry*) calloc(1, sizeof(ConnTrackRegistry));
    if (reg == NULL)
        return false;
    reg->lock = Semaphore_create(1);
    if (reg->lock == NULL) {
        free(reg);
        return false;
    }
    if (maxEvents > 0) {
        reg->events = (ConnTrackEvent*) calloc((size_t) maxEvents, sizeof(ConnTrackEvent));
        if (reg->events == NULL) {
            Semaphore_destroy(reg->lock);
            free(reg);
            return false;
        }
    }
    reg->server = self;
    reg->maxEvents = maxEvents;
    reg->nextConnId = 1;
    reg->next = g_connTrackRegistries;
    g_connTrackRegistries = reg;
    IedServer_setConnectionIndicationHandler(self, connTrack_indicationHandler, reg);
    return true;
}

bool IedServer_connectionTrackingDisable(IedServer self)
{
    ConnTrackRegistry** link = &g_connTrackRegistries;
    ConnTrackRegistry* reg;
    if (self == NULL || IedServer_isRunning(self))
        return false;
    while (*link != NULL && (*link)->server != self)
        link = &(*link)->next;
    if (*link == NULL)
        return true;   /* not enabled: no-op */
    reg = *link;
    *link = reg->next;
    IedServer_setConnectionIndicationHandler(self, NULL, NULL);
    while (reg->entries != NULL) {
        ConnTrackEntry* entry = reg->entries;
        reg->entries = entry->next;
        free(entry->peer);
        free(entry->local);
        free(entry);
    }
    if (reg->events != NULL) {
        int i;
        for (i = 0; i < reg->evCount; i++)
            free(reg->events[(reg->evHead + i) % reg->maxEvents].peer);
        free(reg->events);
    }
    Semaphore_destroy(reg->lock);
    free(reg);
    return true;
}

/* Returns -1 when tracking is not enabled for this server. */
int IedServer_connectionTrackingCount(IedServer self)
{
    ConnTrackRegistry* reg;
    ConnTrackEntry* entry;
    int count = 0;
    if (self == NULL)
        return -1;
    reg = connTrack_find(self);
    if (reg == NULL)
        return -1;
    Semaphore_wait(reg->lock);
    for (entry = reg->entries; entry != NULL; entry = entry->next)
        count++;
    Semaphore_post(reg->lock);
    return count;
}

/* One record per call, built under a single lock acquisition so fields cannot
 * mix across connections: "connId;connectedAtMs;peer;local". NULL when the
 * index is stale (connection gone between count and get) or tracking is off. */
char* IedServer_connectionTrackingGetEntry(IedServer self, int index)
{
    ConnTrackRegistry* reg;
    ConnTrackEntry* entry;
    char* record = NULL;
    if (self == NULL || index < 0)
        return NULL;
    reg = connTrack_find(self);
    if (reg == NULL)
        return NULL;
    Semaphore_wait(reg->lock);
    entry = reg->entries;
    while (entry != NULL && index > 0) {
        entry = entry->next;
        index--;
    }
    if (entry != NULL) {
        const char* peer = entry->peer ? entry->peer : "";
        const char* local = entry->local ? entry->local : "";
        size_t size = strlen(peer) + strlen(local) + 64;
        record = (char*) malloc(size);
        if (record != NULL)
            snprintf(record, size, "%u;%llu;%s;%s", entry->connId,
                     (unsigned long long) entry->connectedAtMs, peer, local);
    }
    Semaphore_post(reg->lock);
    return record;
}

/* Pops the oldest queued connect/disconnect event:
 * "connId;connected;timeMs;peer" (connected: 1/0). NULL when the queue is
 * empty or tracking is off. */
char* IedServer_connectionTrackingPopEvent(IedServer self)
{
    ConnTrackRegistry* reg;
    char* record = NULL;
    if (self == NULL)
        return NULL;
    reg = connTrack_find(self);
    if (reg == NULL)
        return NULL;
    Semaphore_wait(reg->lock);
    if (reg->evCount > 0) {
        ConnTrackEvent* ev = &reg->events[reg->evHead];
        const char* peer = ev->peer ? ev->peer : "";
        size_t size = strlen(peer) + 64;
        record = (char*) malloc(size);
        if (record != NULL)
            snprintf(record, size, "%u;%d;%llu;%s", ev->connId, ev->connected,
                     (unsigned long long) ev->timeMs, peer);
        free(ev->peer);
        ev->peer = NULL;
        reg->evHead = (reg->evHead + 1) % reg->maxEvents;
        reg->evCount--;
    }
    Semaphore_post(reg->lock);
    return record;
}
%}

/* The record/event getters return malloc'd buffers that Python must own.
 * %newobject makes SWIG free them after conversion; the explicit newfree
 * typemap forces free() (the C++-mode default would be delete[]). No other
 * wrapped function returns a %newobject char*, so the global typemap only
 * affects these two. */
%newobject IedServer_connectionTrackingGetEntry;
%newobject IedServer_connectionTrackingPopEvent;
%typemap(newfree) char* { free($1); }

bool IedServer_connectionTrackingEnable(IedServer self, int maxEvents);
bool IedServer_connectionTrackingDisable(IedServer self);
int IedServer_connectionTrackingCount(IedServer self);
char* IedServer_connectionTrackingGetEntry(IedServer self, int index);
char* IedServer_connectionTrackingPopEvent(IedServer self);

/* Goose Subscriber section */
%{
struct sGooseSubscriber;
typedef struct sGooseSubscriber* GooseSubscriber;
#include "goose_subscriber.h"
#include "goose_receiver.h"

void GooseSubscriber_setDstMac(GooseSubscriber subscriber,
                               uint8_t dst_mac_0,
                               uint8_t dst_mac_1,
                               uint8_t dst_mac_2,
                               uint8_t dst_mac_3,
                               uint8_t dst_mac_4,
                               uint8_t dst_mac_5)
{
    uint8_t dst_mac[6];
    dst_mac[0] = dst_mac_0;
    dst_mac[1] = dst_mac_1;
    dst_mac[2] = dst_mac_2;
    dst_mac[3] = dst_mac_3;
    dst_mac[4] = dst_mac_4;
    dst_mac[5] = dst_mac_5;

    GooseSubscriber_setDstMac(subscriber, dst_mac);
}
%}

/* Safety checks for GOOSE APIs to prevent segfaults from invalid args */
%exception GooseSubscriber_create {
    if (!arg1 || strlen(arg1) == 0) {
        PyErr_SetString(PyExc_ValueError,
            "goCBRef must not be empty or NULL");
        SWIG_fail;
    }
    $action
    if (!result) {
        PyErr_SetString(PyExc_RuntimeError,
            "GooseSubscriber_create returned NULL");
        SWIG_fail;
    }
}

%exception GooseReceiver_start {
    if (arg1 && GooseReceiver_isRunning(arg1)) {
        PyErr_SetString(PyExc_RuntimeError,
            "GooseReceiver is already running");
        SWIG_fail;
    }
    $action
}

%exception GooseReceiver_startThreadless {
    if (arg1 && GooseReceiver_isRunning(arg1)) {
        PyErr_SetString(PyExc_RuntimeError,
            "GooseReceiver is already running");
        SWIG_fail;
    }
    $action
}

%include "goose_subscriber.h"
%include "goose_receiver.h"

/* Clear GOOSE-specific exception handlers so they don't affect later functions */
%exception GooseSubscriber_create;
%exception GooseReceiver_start;
%exception GooseReceiver_startThreadless;

void GooseSubscriber_setDstMac(GooseSubscriber subscriber,
                               uint8_t dst_mac_0,
                               uint8_t dst_mac_1,
                               uint8_t dst_mac_2,
                               uint8_t dst_mac_3,
                               uint8_t dst_mac_4,
                               uint8_t dst_mac_5);

/* Sampled Values section (L2 publisher + subscriber). Included before the event
 * handlers so the SV director (svHandler.hpp) sees the SVSubscriber types. */
%{
#include "sv_publisher.h"
#include "sv_subscriber.h"
%}
/* Deprecated SV aliases: declared in the headers but NOT compiled into the
 * v1.6.x library (checked against v1.6.1 through v1.6.3). Without these %ignore's
 * SWIG emits wrappers that reference
 * undefined symbols, so `import pyiec61850.pyiec61850` fails to load with
 * "undefined symbol: SampledValuesPublisher_create". Use the real SVPublisher_*
 * / SV_ASDU replacements (SVPublisher_ASDU_*) instead. */
%ignore SampledValuesPublisher_create;
%ignore SampledValuesPublisher_addASDU;
%ignore SampledValuesPublisher_destroy;
%ignore SampledValuesPublisher_publish;
%ignore SampledValuesPublisher_setupComplete;
%ignore SV_ASDU_addINT8;
%ignore SV_ASDU_addINT32;
%ignore SV_ASDU_addINT64;
%ignore SV_ASDU_addFLOAT;
%ignore SV_ASDU_addFLOAT64;
%ignore SV_ASDU_setINT8;
%ignore SV_ASDU_setINT32;
%ignore SV_ASDU_setINT64;
%ignore SV_ASDU_setFLOAT;
%ignore SV_ASDU_setFLOAT64;
%ignore SV_ASDU_setSmpCnt;
%ignore SV_ASDU_getSmpCnt;
%ignore SV_ASDU_increaseSmpCnt;
%ignore SV_ASDU_setSmpMod;
%ignore SV_ASDU_setSmpRate;
%ignore SV_ASDU_setRefrTm;
%ignore SV_ASDU_resetBuffer;
/* Declared in sv_subscriber.h but not exported by the Windows libiec61850 build
 * (links fine on Linux) — wrapping it makes the .pyd link fail with LNK2019.
 * The sample-synch flag is a minor field, so drop it for cross-platform builds. */
%ignore SVSubscriber_ASDU_getSmpSynch;
%include "sv_publisher.h"
%include "sv_subscriber.h"

/* Event Handler section */
%feature("director") RCBHandler;
%feature("director") GooseHandler;
%feature("director") CommandTermHandler;
%feature("director") CheckHandlerForPython;
%feature("director") WaitForExecutionHandlerForPython;
%feature("director") ControlHandlerForPython;
%feature("director") InformationReportHandler;
%feature("director") SVHandler;
%{
#include "eventHandlers/eventHandler.hpp"
#include "eventHandlers/reportControlBlockHandler.hpp"
#include "eventHandlers/gooseHandler.hpp"
#include "eventHandlers/commandTermHandler.hpp"
#include "eventHandlers/controlActionHandler.hpp"
#include "eventHandlers/informationReportHandler.hpp"
#include "eventHandlers/svHandler.hpp"
std::map< std::string, EventSubscriber*> EventSubscriber::m_subscriber_map = {};
%}

%include "eventHandlers/eventHandler.hpp"
%include "eventHandlers/reportControlBlockHandler.hpp"
%include "eventHandlers/gooseHandler.hpp"
%include "eventHandlers/commandTermHandler.hpp"
%include "eventHandlers/controlActionHandler.hpp"
%include "eventHandlers/informationReportHandler.hpp"
%include "eventHandlers/svHandler.hpp"

/* Goose Publisher section */
%{
#include "goose_publisher.h"
#include <string.h>
#include <stdlib.h>

void LinkedList_destroyDeep_MmsValueDelete(LinkedList dataSetValues)
{
    LinkedList_destroyDeep(dataSetValues, (LinkedListValueDeleteFunction) MmsValue_delete);
}
/* Append a heap-allocated copy of a string to a LinkedList<char*>. SWIG cannot
 * put a Python str into the void* slot of LinkedList_add, so callers building a
 * list of references (e.g. IedConnection_createDataSet elements) use this and
 * free it with LinkedList_destroyDeepStringFree. */
void LinkedList_addStringCopy(LinkedList list, const char* str)
{
    /* Portable strdup: MSVC deprecates strdup (C4996). */
    size_t n = strlen(str) + 1;
    char* copy = (char*) malloc(n);
    if (copy != NULL) {
        memcpy(copy, str, n);
        LinkedList_add(list, (void*) copy);
    }
}
void LinkedList_destroyDeepStringFree(LinkedList list)
{
    LinkedList_destroyDeep(list, (LinkedListValueDeleteFunction) free);
}
void CommParameters_setDstAddress(CommParameters *gooseCommParameters,
                                  uint8_t dst_mac_0,
                                  uint8_t dst_mac_1,
                                  uint8_t dst_mac_2,
                                  uint8_t dst_mac_3,
                                  uint8_t dst_mac_4,
                                  uint8_t dst_mac_5)
{
    gooseCommParameters->dstAddress[0] = dst_mac_0;
    gooseCommParameters->dstAddress[1] = dst_mac_1;
    gooseCommParameters->dstAddress[2] = dst_mac_2;
    gooseCommParameters->dstAddress[3] = dst_mac_3;
    gooseCommParameters->dstAddress[4] = dst_mac_4;
    gooseCommParameters->dstAddress[5] = dst_mac_5;
}
%}
%include "goose_publisher.h"
void LinkedList_destroyDeep_MmsValueDelete(LinkedList dataSetValues);
void LinkedList_addStringCopy(LinkedList list, const char* str);
void LinkedList_destroyDeepStringFree(LinkedList list);
void CommParameters_setDstAddress(CommParameters *gooseCommParameters,
                                  uint8_t dst_mac_0,
                                  uint8_t dst_mac_1,
                                  uint8_t dst_mac_2,
                                  uint8_t dst_mac_3,
                                  uint8_t dst_mac_4,
                                  uint8_t dst_mac_5);


/* ================================================================
 * Helpers added to make otherwise-uncallable client APIs usable from Python.
 * ================================================================ */
%{
/* SVSubscriber_create takes a raw uint8_t* ethAddr with no SWIG typemap, so a
 * per-MAC SV filter could not be set from Python (passing bytes raised
 * TypeError). Mirror the GOOSE setDstMac six-byte-arg pattern. */
SVSubscriber SVSubscriber_createWithDstMac(uint8_t b0, uint8_t b1, uint8_t b2,
                                           uint8_t b3, uint8_t b4, uint8_t b5,
                                           uint16_t appID)
{
    uint8_t mac[6];
    mac[0] = b0; mac[1] = b1; mac[2] = b2;
    mac[3] = b3; mac[4] = b4; mac[5] = b5;
    return SVSubscriber_create(mac, appID);
}

/* The queryLog* client functions report continuation via a bool* moreFollows
 * out-param that SWIG cannot fill from Python (no typemap), and the raw calls
 * also need a caller-owned IedClientError*, so they were uncallable. These
 * wrappers own the error internally and return the journal LinkedList (NULL on
 * error, wrapped natively by SWIG); the py_moreFollows argout typemap below
 * appends the continuation flag, yielding a (journalList, moreFollows) tuple. */
LinkedList pyWrap_queryLogByTime(IedConnection self, const char* logRef,
                                 uint64_t startTime, uint64_t endTime,
                                 bool* py_moreFollows)
{
    IedClientError error = IED_ERROR_OK;
    return IedConnection_queryLogByTime(self, &error, logRef, startTime, endTime,
                                        py_moreFollows);
}

LinkedList pyWrap_queryLogAfter(IedConnection self, const char* logRef,
                                MmsValue* entryID, uint64_t timeStamp,
                                bool* py_moreFollows)
{
    IedClientError error = IED_ERROR_OK;
    return IedConnection_queryLogAfter(self, &error, logRef, entryID, timeStamp,
                                       py_moreFollows);
}
%}
SVSubscriber SVSubscriber_createWithDstMac(uint8_t b0, uint8_t b1, uint8_t b2,
                                           uint8_t b3, uint8_t b4, uint8_t b5,
                                           uint16_t appID);

/* Return the continuation flag as a second tuple element (list, moreFollows). */
%typemap(in, numinputs=0) bool* py_moreFollows (bool temp) {
    temp = false;
    $1 = &temp;
}
%typemap(argout) bool* py_moreFollows {
    PyObject *mf = PyBool_FromLong(*$1 ? 1 : 0);
    PyObject *old_result = $result;
    $result = PyTuple_New(2);
    PyTuple_SetItem($result, 0, old_result);
    PyTuple_SetItem($result, 1, mf);
}
LinkedList pyWrap_queryLogByTime(IedConnection self, const char* logRef,
                                 uint64_t startTime, uint64_t endTime,
                                 bool* py_moreFollows);
LinkedList pyWrap_queryLogAfter(IedConnection self, const char* logRef,
                                MmsValue* entryID, uint64_t timeStamp,
                                bool* py_moreFollows);
%clear bool* py_moreFollows;

/* Wrapper for synchronous functions */
%{
#include "servicePythonWrapper.hpp"
%}
%include "servicePythonWrapper.hpp"
