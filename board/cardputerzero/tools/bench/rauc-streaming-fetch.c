#include <curl/curl.h>
#include <stdio.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	if (argc != 3)
		return 2;
	if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK)
		return 1;
	CURL *curl = curl_easy_init();
	FILE *output = fopen(argv[2], "wb");
	if (!curl || !output) {
		if (output)
			fclose(output);
		curl_easy_cleanup(curl);
		curl_global_cleanup();
		return 1;
	}
	curl_easy_setopt(curl, CURLOPT_URL, argv[1]);
	curl_easy_setopt(curl, CURLOPT_WRITEDATA, output);
	curl_easy_setopt(curl, CURLOPT_CAINFO, "/etc/ssl/certs/ca-certificates.crt");
	curl_easy_setopt(curl, CURLOPT_SSL_VERIFYPEER, 1L);
	curl_easy_setopt(curl, CURLOPT_SSL_VERIFYHOST, 2L);
	curl_easy_setopt(curl, CURLOPT_SSLVERSION, CURL_SSLVERSION_TLSv1_2);
	curl_easy_setopt(curl, CURLOPT_PROTOCOLS_STR, "https");
	curl_easy_setopt(curl, CURLOPT_PROXY, "");
	curl_easy_setopt(curl, CURLOPT_FAILONERROR, 1L);
	curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT, 10L);
	curl_easy_setopt(curl, CURLOPT_TIMEOUT, 60L);
	CURLcode result = curl_easy_perform(curl);
	int failed = fclose(output) != 0 || result != CURLE_OK;
	if (failed) {
		fprintf(stderr, "fixture-fetch: %s\n", curl_easy_strerror(result));
		unlink(argv[2]);
	}
	curl_easy_cleanup(curl);
	curl_global_cleanup();
	return failed;
}
