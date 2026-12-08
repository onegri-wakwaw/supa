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

#include <openssl/evp.h>
#include <openssl/x509.h>

#include <mosquitto.h>

#define MAX_BINDINGS 1024
#define FINGERPRINT_HEX_LENGTH 64
#define MAX_DEVICE_ID_LENGTH 64
#define MAX_LINE_LENGTH 256
#define MAX_PATH_LENGTH 4096
#define MAX_MD_LENGTH EVP_MAX_MD_SIZE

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

static int is_lower_hex(const char *value)
{
	size_t index;

	if(strlen(value) != FINGERPRINT_HEX_LENGTH){
		return 0;
	}
	for(index = 0; index < FINGERPRINT_HEX_LENGTH; index++){
		if(!isxdigit((unsigned char)value[index])){
			return 0;
		}
	}
	return 1;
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
		size_t index;

		while(isspace((unsigned char)*cursor)){
			cursor++;
		}
		if(*cursor == '\0' || *cursor == '#'){
			continue;
		}
		if(sscanf(cursor, "%64s %64s", fingerprint, device_id) != 2){
			fprintf(stderr, "registry_cert_binding: malformed map line\n");
			fclose(handle);
			return -1;
		}
		if(!is_lower_hex(fingerprint) || device_id[0] == '\0'
				|| strlen(device_id) > MAX_DEVICE_ID_LENGTH){
			fprintf(stderr, "registry_cert_binding: invalid map entry\n");
			fclose(handle);
			return -1;
		}
		if(count >= MAX_BINDINGS){
			fprintf(stderr, "registry_cert_binding: map exceeds binding limit\n");
			fclose(handle);
			return -1;
		}
		for(index = 0; index < FINGERPRINT_HEX_LENGTH; index++){
			table->items[count].fingerprint[index] =
				(char)tolower((unsigned char)fingerprint[index]);
		}
		table->items[count].fingerprint[FINGERPRINT_HEX_LENGTH] = '\0';
		snprintf(table->items[count].device_id, sizeof(table->items[count].device_id),
			"%s", device_id);
		count++;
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

static int basic_auth_callback(int event, void *event_data, void *userdata)
{
	struct mosquitto_evt_basic_auth *event_basic = event_data;
	unsigned char digest[MAX_MD_LENGTH];
	unsigned int digest_length = 0;
	char fingerprint[FINGERPRINT_HEX_LENGTH + 1];
	char device_id[MAX_DEVICE_ID_LENGTH + 1];
	X509 *certificate;
	size_t index;
	int digest_ok;
	int authorized = 0;

	(void)event;
	(void)userdata;

	certificate = (X509 *)mosquitto_client_certificate(event_basic->client);
	if(certificate == NULL){
		return MOSQ_ERR_AUTH;
	}
	digest_ok = X509_digest(certificate, EVP_sha256(), digest, &digest_length);
	X509_free(certificate);
	if(!digest_ok || digest_length != 32){
		return MOSQ_ERR_AUTH;
	}
	for(index = 0; index < digest_length; index++){
		snprintf(fingerprint + (index * 2), sizeof(fingerprint) - (index * 2),
			"%02x", digest[index]);
	}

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

	(void)event;
	(void)event_data;
	(void)userdata;

	next = empty_table();
	if(next == NULL){
		fprintf(stderr, "registry_cert_binding: out of memory during reload\n");
		return MOSQ_ERR_NOMEM;
	}
	if(load_table(g_path, next) != 0){
		/* Fail closed: a malformed or missing map removes every binding. */
		next->count = 0;
		replace_table(next);
		return MOSQ_ERR_INVAL;
	}
	replace_table(next);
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
	if(load_table(g_path, g_table) != 0){
		free(g_table);
		g_table = NULL;
		return MOSQ_ERR_INVAL;
	}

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
	mosquitto_plugin_set_info(identifier, "supa-registry-cert-binding", "0.1.0");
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
