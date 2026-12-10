#define _POSIX_C_SOURCE 200809L
/*
 * Isolated MQTT POC plugin: bind a client certificate fingerprint to a Registry
 * device identity before Mosquitto evaluates the rendered topic ACL.
 *
 * This is test-only code. It proves the broker-side check needed for the A3
 * acceptance evidence; it is not a production authentication plugin.
 */
#include <ctype.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>

#include <openssl/evp.h>
#include <openssl/x509.h>

#include <mosquitto.h>

#define MAX_BINDINGS 1024
#define MAX_KICK_CLIENTS 1024
#define FINGERPRINT_HEX_LENGTH 64
#define MAX_DEVICE_ID_LENGTH 64
#define MAX_LINE_LENGTH 256
#define MAX_PATH_LENGTH 4096
#define MAX_MD_LENGTH EVP_MAX_MD_SIZE
#define REVALIDATE_INTERVAL_SECONDS 1
#define DEFAULT_AUTHORIZATION_TTL_SECONDS 50

struct kick_list {
	size_t count;
	int kick_all;
	char *client_ids[MAX_KICK_CLIENTS];
};

struct binding {
	char fingerprint[FINGERPRINT_HEX_LENGTH + 1];
	char device_id[MAX_DEVICE_ID_LENGTH + 1];
};

struct binding_table {
	size_t count;
	struct binding items[MAX_BINDINGS];
};

static struct binding_table *g_table;
static char g_path[MAX_PATH_LENGTH];
static pthread_rwlock_t g_lock = PTHREAD_RWLOCK_INITIALIZER;
static struct timespec g_authorization_updated;
static long g_authorization_ttl_s = DEFAULT_AUTHORIZATION_TTL_SECONDS;
static int g_authorization_fresh;
static int g_stale_reported;
static struct stat g_last_sync_stat;
static int g_has_sync_stat;

static int is_lower_hex(const char *value)
{
	size_t index;

	if(strlen(value) != FINGERPRINT_HEX_LENGTH){
		return 0;
	}
	for(index = 0; index < FINGERPRINT_HEX_LENGTH; index++){
		if(!((value[index] >= '0' && value[index] <= '9')
				|| (value[index] >= 'a' && value[index] <= 'f'))){
			return 0;
		}
	}
	return 1;
}

static int is_canonical_uuid(const char *value)
{
	size_t index;

	if(value == NULL || strlen(value) != 36){
		return 0;
	}
	for(index = 0; index < 36; index++){
		if(index == 8 || index == 13 || index == 18 || index == 23){
			if(value[index] != '-'){
				return 0;
			}
		}else if(!((value[index] >= '0' && value[index] <= '9')
				|| (value[index] >= 'a' && value[index] <= 'f'))){
			return 0;
		}
	}
	return 1;
}

static int same_file_version(const struct stat *left, const struct stat *right)
{
	return left->st_dev == right->st_dev
		&& left->st_ino == right->st_ino
		&& left->st_size == right->st_size
		&& left->st_mtim.tv_sec == right->st_mtim.tv_sec
		&& left->st_mtim.tv_nsec == right->st_mtim.tv_nsec
		&& left->st_ctim.tv_sec == right->st_ctim.tv_sec
		&& left->st_ctim.tv_nsec == right->st_ctim.tv_nsec;
}

static int load_table(const char *path, struct binding_table *table)
{
	FILE *handle;
	char line[MAX_LINE_LENGTH];
	size_t count = 0;

	handle = fopen(path, "r");
	if(handle == NULL){
		fprintf(stderr, "registry_cert_binding: cannot open map file %s\n", path);
		return -1;
	}
	while(fgets(line, sizeof(line), handle) != NULL){
		char fingerprint[FINGERPRINT_HEX_LENGTH + 1];
		char device_id[MAX_DEVICE_ID_LENGTH + 1];
		char *cursor = line;
		char *token_start;
		size_t token_length;
		size_t index;
		int has_newline = strchr(line, '\n') != NULL;

		if(!has_newline && !feof(handle)){
			fprintf(stderr, "registry_cert_binding: overlong map line\n");
			fclose(handle);
			return -1;
		}
		while(isspace((unsigned char)*cursor)){
			cursor++;
		}
		if(*cursor == '\0' || *cursor == '#'){
			continue;
		}

		token_start = cursor;
		while(*cursor != '\0' && !isspace((unsigned char)*cursor)){
			cursor++;
		}
		token_length = (size_t)(cursor - token_start);
		if(token_length != FINGERPRINT_HEX_LENGTH){
			fprintf(stderr, "registry_cert_binding: malformed fingerprint token\n");
			fclose(handle);
			return -1;
		}
		memcpy(fingerprint, token_start, token_length);
		fingerprint[token_length] = '\0';

		while(isspace((unsigned char)*cursor)){
			cursor++;
		}
		token_start = cursor;
		while(*cursor != '\0' && !isspace((unsigned char)*cursor)){
			cursor++;
		}
		token_length = (size_t)(cursor - token_start);
		if(token_length != 36){
			fprintf(stderr, "registry_cert_binding: malformed device UUID token\n");
			fclose(handle);
			return -1;
		}
		memcpy(device_id, token_start, token_length);
		device_id[token_length] = '\0';

		while(*cursor != '\0' && isspace((unsigned char)*cursor)){
			cursor++;
		}
		if(*cursor != '\0' || !is_lower_hex(fingerprint) || !is_canonical_uuid(device_id)){
			fprintf(stderr, "registry_cert_binding: invalid or trailing map data\n");
			fclose(handle);
			return -1;
		}
		if(count >= MAX_BINDINGS){
			fprintf(stderr, "registry_cert_binding: map exceeds binding limit\n");
			fclose(handle);
			return -1;
		}
		for(index = 0; index < count; index++){
			if(strcmp(table->items[index].fingerprint, fingerprint) == 0){
				fprintf(stderr, "registry_cert_binding: duplicate certificate fingerprint\n");
				fclose(handle);
				return -1;
			}
		}
		memcpy(table->items[count].fingerprint, fingerprint, FINGERPRINT_HEX_LENGTH + 1);
		memcpy(table->items[count].device_id, device_id, 37);
		count++;
	}
	if(ferror(handle)){
		fprintf(stderr, "registry_cert_binding: error reading map file\n");
		fclose(handle);
		return -1;
	}
	fclose(handle);
	table->count = count;
	return 0;
}

static void replace_table(struct binding_table *next)
{
	struct binding_table *previous;

	pthread_rwlock_wrlock(&g_lock);
	previous = g_table;
	g_table = next;
	pthread_rwlock_unlock(&g_lock);
	free(previous);
}

static struct binding_table *empty_table(void)
{
	struct binding_table *table = calloc(1, sizeof(*table));
	return table;
}

static int certificate_fingerprint(X509 *certificate, char *fingerprint, size_t fingerprint_size)
{
	unsigned char digest[MAX_MD_LENGTH];
	unsigned int digest_length = 0;
	size_t index;

	if(fingerprint_size < FINGERPRINT_HEX_LENGTH + 1){
		return -1;
	}
	if(!X509_digest(certificate, EVP_sha256(), digest, &digest_length)
			|| digest_length != 32){
		return -1;
	}
	for(index = 0; index < digest_length; index++){
		snprintf(fingerprint + (index * 2), fingerprint_size - (index * 2),
			"%02x", digest[index]);
	}
	return 0;
}

static int binding_exists(const char *fingerprint)
{
	size_t index;
	int found = 0;

	pthread_rwlock_rdlock(&g_lock);
	if(g_table != NULL){
		for(index = 0; index < g_table->count; index++){
			if(strcmp(g_table->items[index].fingerprint, fingerprint) == 0){
				found = 1;
				break;
			}
		}
	}
	pthread_rwlock_unlock(&g_lock);
	return found;
}

static int certificate_is_current(X509 *certificate)
{
	return X509_cmp_current_time(X509_get0_notBefore(certificate)) <= 0
		&& X509_cmp_current_time(X509_get0_notAfter(certificate)) > 0;
}

static void mark_authorization_stale(void)
{
	pthread_rwlock_wrlock(&g_lock);
	g_authorization_fresh = 0;
	pthread_rwlock_unlock(&g_lock);
}

static int mark_authorization_fresh(void)
{
	struct timespec now;

	if(clock_gettime(CLOCK_MONOTONIC, &now) != 0){
		mark_authorization_stale();
		return -1;
	}
	pthread_rwlock_wrlock(&g_lock);
	g_authorization_updated = now;
	g_authorization_fresh = 1;
	g_stale_reported = 0;
	pthread_rwlock_unlock(&g_lock);
	return 0;
}

static int authorization_is_stale(void)
{
	struct timespec now;
	struct timespec updated;
	int fresh;
	long ttl;
	int stale;

	pthread_rwlock_rdlock(&g_lock);
	fresh = g_authorization_fresh;
	updated = g_authorization_updated;
	ttl = g_authorization_ttl_s;
	pthread_rwlock_unlock(&g_lock);

	if(!fresh || clock_gettime(CLOCK_MONOTONIC, &now) != 0){
		return 1;
	}
	stale = (now.tv_sec - updated.tv_sec) > ttl
		|| ((now.tv_sec - updated.tv_sec) == ttl && now.tv_nsec >= updated.tv_nsec);
	return stale;
}

static int collect_disallowed_client(const struct mosquitto *client, void *context)
{
	struct kick_list *kicks = context;
	const char *client_id;
	X509 *certificate;
	char fingerprint[FINGERPRINT_HEX_LENGTH + 1];
	char *copy;
	size_t length;
	int allowed = 0;

	certificate = (X509 *)mosquitto_client_certificate(client);
	if(certificate != NULL){
		if(certificate_fingerprint(certificate, fingerprint, sizeof(fingerprint)) == 0
				&& certificate_is_current(certificate)
				&& binding_exists(fingerprint)){
			allowed = 1;
		}
		X509_free(certificate);
	}
	if(allowed && !kicks->kick_all){
		return MOSQ_ERR_SUCCESS;
	}

	client_id = mosquitto_client_id(client);
	if(client_id == NULL || kicks->count >= MAX_KICK_CLIENTS){
		return MOSQ_ERR_SUCCESS;
	}
	length = strlen(client_id);
	copy = malloc(length + 1);
	if(copy == NULL){
		fprintf(stderr, "registry_cert_binding: out of memory during revalidation\n");
		return MOSQ_ERR_SUCCESS;
	}
	memcpy(copy, client_id, length + 1);
	kicks->client_ids[kicks->count] = copy;
	kicks->count++;
	return MOSQ_ERR_SUCCESS;
}

static int tick_callback(int event, void *event_data, void *userdata)
{
	struct mosquitto_evt_tick *tick = event_data;
	struct kick_list kicks;
	size_t index;

	(void)event;
	(void)userdata;

	if(tick == NULL){
		return MOSQ_ERR_INVAL;
	}
	/* The broker calls this callback again after the advertised interval. */
	tick->next_s = REVALIDATE_INTERVAL_SECONDS;
	tick->next_ms = 0;

	memset(&kicks, 0, sizeof(kicks));
	if(authorization_is_stale()){
		if(!g_stale_reported){
			fprintf(stderr,
				"registry_cert_binding: authorization cache is stale; disconnecting all clients\n");
			g_stale_reported = 1;
		}
		kicks.kick_all = 1;
	}else if(g_stale_reported){
		g_stale_reported = 0;
	}
	mosquitto_apply_on_all_clients(collect_disallowed_client, &kicks);
	for(index = 0; index < kicks.count; index++){
		fprintf(stderr,
			"registry_cert_binding: disconnecting unauthorized, expired, or stale client\n");
		mosquitto_kick_client_by_clientid(kicks.client_ids[index], false);
		free(kicks.client_ids[index]);
	}
	return MOSQ_ERR_SUCCESS;
}

static int basic_auth_callback(int event, void *event_data, void *userdata)
{
	struct mosquitto_evt_basic_auth *event_basic = event_data;
	char fingerprint[FINGERPRINT_HEX_LENGTH + 1];
	char device_id[MAX_DEVICE_ID_LENGTH + 1];
	X509 *certificate;
	size_t index;
	int authorized = 0;

	(void)event;
	(void)userdata;

	if(authorization_is_stale()){
		return MOSQ_ERR_AUTH;
	}

	certificate = (X509 *)mosquitto_client_certificate(event_basic->client);
	if(certificate == NULL){
		return MOSQ_ERR_AUTH;
	}
	if(certificate_fingerprint(certificate, fingerprint, sizeof(fingerprint)) != 0
			|| !certificate_is_current(certificate)){
		X509_free(certificate);
		return MOSQ_ERR_AUTH;
	}
	X509_free(certificate);

	pthread_rwlock_rdlock(&g_lock);
	if(g_table != NULL){
		for(index = 0; index < g_table->count; index++){
			if(strcmp(g_table->items[index].fingerprint, fingerprint) == 0){
				snprintf(device_id, sizeof(device_id), "%s",
					g_table->items[index].device_id);
				authorized = 1;
				break;
			}
		}
	}
	pthread_rwlock_unlock(&g_lock);
	if(!authorized){
		return MOSQ_ERR_AUTH;
	}
	if(mosquitto_set_username(event_basic->client, device_id) != MOSQ_ERR_SUCCESS){
		return MOSQ_ERR_AUTH;
	}
	return MOSQ_ERR_SUCCESS;
}

static int reload_callback(int event, void *event_data, void *userdata)
{
	struct binding_table *next;
	struct stat before;
	struct stat after;

	(void)event;
	(void)event_data;
	(void)userdata;

	if(stat(g_path, &before) != 0){
		fprintf(stderr, "registry_cert_binding: cannot stat Registry binding snapshot\n");
		next = empty_table();
		if(next == NULL){
			return MOSQ_ERR_NOMEM;
		}
		replace_table(next);
		mark_authorization_stale();
		return MOSQ_ERR_SUCCESS;
	}

	/*
	 * SIGHUP alone is not a Registry synchronization event. Only a newly
	 * atomically-published binding snapshot may refresh the authorization TTL.
	 */
	if(g_has_sync_stat && same_file_version(&before, &g_last_sync_stat)){
		return MOSQ_ERR_SUCCESS;
	}

	next = empty_table();
	if(next == NULL){
		fprintf(stderr, "registry_cert_binding: out of memory during reload\n");
		return MOSQ_ERR_NOMEM;
	}
	if(load_table(g_path, next) != 0 || stat(g_path, &after) != 0
			|| !same_file_version(&before, &after)){
		/* Keep Mosquitto running, but clear authorization and deny all clients. */
		fprintf(stderr, "registry_cert_binding: binding snapshot is invalid or changed during reload\n");
		next->count = 0;
		replace_table(next);
		mark_authorization_stale();
		return MOSQ_ERR_SUCCESS;
	}
	replace_table(next);
	g_last_sync_stat = after;
	g_has_sync_stat = 1;
	if(mark_authorization_fresh() != 0){
		fprintf(stderr, "registry_cert_binding: monotonic clock unavailable; authorization remains stale\n");
		mark_authorization_stale();
		return MOSQ_ERR_SUCCESS;
	}
	return MOSQ_ERR_SUCCESS;
}

static int copy_option(const char *key, const char *value, char *target, size_t target_size)
{
	if(key == NULL || value == NULL || strlen(value) == 0 || strlen(value) >= target_size){
		return -1;
	}
	snprintf(target, target_size, "%s", value);
	return 0;
}

MOSQUITTO_PLUGIN_DECLARE_VERSION(5);

int mosquitto_plugin_init(mosquitto_plugin_id_t *identifier, void **userdata,
		struct mosquitto_opt *options, int option_count)
{
	int index;
	int found_path = 0;
	int register_result;
	const char *ttl_value;

	(void)userdata;

	for(index = 0; index < option_count; index++){
		if(strcmp(options[index].key, "map_file") == 0){
			if(copy_option(options[index].key, options[index].value,
					g_path, sizeof(g_path)) != 0){
				return MOSQ_ERR_INVAL;
			}
			found_path = 1;
		}
	}
	if(!found_path){
		fprintf(stderr, "registry_cert_binding: plugin_opt_map_file is required\n");
		return MOSQ_ERR_INVAL;
	}

	g_table = empty_table();
	if(g_table == NULL){
		return MOSQ_ERR_NOMEM;
	}
	{
		struct stat before;
		struct stat after;

		if(stat(g_path, &before) != 0 || load_table(g_path, g_table) != 0
				|| stat(g_path, &after) != 0 || !same_file_version(&before, &after)){
			free(g_table);
			g_table = NULL;
			return MOSQ_ERR_INVAL;
		}
		g_last_sync_stat = after;
		g_has_sync_stat = 1;
	}
	ttl_value = getenv("SUPA_MQTT_AUTHORIZATION_TTL_SECONDS");
	if(ttl_value != NULL && ttl_value[0] != '\0'){
		char *end = NULL;
		long parsed = strtol(ttl_value, &end, 10);
		if(end == ttl_value || *end != '\0' || parsed < 1 || parsed > 55){
			fprintf(stderr,
				"registry_cert_binding: invalid SUPA_MQTT_AUTHORIZATION_TTL_SECONDS\n");
			free(g_table);
			g_table = NULL;
			return MOSQ_ERR_INVAL;
		}
		g_authorization_ttl_s = parsed;
	}
	/*
	 * Startup-loaded disk state is not proof of a fresh Registry sync.
	 * Keep the plugin deny-all until the watcher successfully SIGHUP-reloads
	 * an atomically rendered Registry snapshot.
	 */
	mark_authorization_stale();

	register_result = mosquitto_callback_register(
		identifier, MOSQ_EVT_BASIC_AUTH, basic_auth_callback, NULL, NULL);
	if(register_result != MOSQ_ERR_SUCCESS){
		free(g_table);
		g_table = NULL;
		return register_result;
	}
	register_result = mosquitto_callback_register(
		identifier, MOSQ_EVT_RELOAD, reload_callback, NULL, NULL);
	if(register_result != MOSQ_ERR_SUCCESS){
		return register_result;
	}
	register_result = mosquitto_callback_register(
		identifier, MOSQ_EVT_TICK, tick_callback, NULL, NULL);
	if(register_result != MOSQ_ERR_SUCCESS){
		return register_result;
	}
	mosquitto_plugin_set_info(identifier, "supa-registry-cert-binding", "0.2.0");
	return MOSQ_ERR_SUCCESS;
}

int mosquitto_plugin_cleanup(void *userdata, struct mosquitto_opt *options, int option_count)
{
	(void)userdata;
	(void)options;
	(void)option_count;

	pthread_rwlock_wrlock(&g_lock);
	free(g_table);
	g_table = NULL;
	pthread_rwlock_unlock(&g_lock);
	return MOSQ_ERR_SUCCESS;
}
