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

%typemap(check) TLSConfiguration {
    if (!$1 && strstr("$symname", "_destroy") == NULL) {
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
 * v1.6.1 library. Without these %ignore's SWIG emits wrappers that reference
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


/* Wrapper for synchronous functions */
%{
#include "servicePythonWrapper.hpp"
%}
%include "servicePythonWrapper.hpp"
