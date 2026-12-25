(ns metabase.api-routes.portfolio-proxy
  "Forward only the IRRBB operations supported by the calculation gateway."
  (:require
   [clj-http.client :as http]
   [clojure.string :as str]
   [metabase.api-routes.portfolio-settings :as settings]
   [metabase.api.common :as api]
   [metabase.util.log :as log])
  (:import
   (java.io InputStream)
   (java.net SocketException SocketTimeoutException URI URISyntaxException UnknownHostException)
   (javax.net.ssl SSLException)))

(set! *warn-on-reflection* true)

(def ^:private dev-gateway "https://95.31.6.128:61945")
(def ^:private origin "https://curves-dev.faberge-eggs.ru")

(defn- read-path? [path]
  (or (#{"/dashboard/runs" "/dashboard/deals" "/dashboard/table" "/dashboard/deal_tracer.csv"} path)
      (re-matches #"/v1/runs/[a-zA-Z0-9-]+/(summary|details|export)" path)))

(defn- failure [status message]
  {:status status :body {:message message}})

(defn- gateway-origin []
  (when-let [configured (or (settings/portfolio-gateway-url)
                            (when-not (settings/portfolio-proxy-restricted) dev-gateway))]
    (try
      (let [uri (URI. configured)]
        (when (and (= "https" (.getScheme uri))
                   (.getHost uri)
                   (or (= -1 (.getPort uri)) (<= 1 (.getPort uri) 65535))
                   (not (.getUserInfo uri))
                   (not (.getQuery uri))
                   (not (.getFragment uri))
                   (#{"" "/"} (.getPath uri)))
          (str "https://" (.getRawAuthority uri))))
      (catch URISyntaxException _ nil))))

(defn- gateway-failure [status code]
  ;; Never log the query string, the upstream response or credentials.
  (log/warnf "Portfolio gateway request failed (%s)" code)
  {:status status :headers {"Cache-Control" "no-store"}
   :body {:message "Portfolio gateway unavailable" :code code}})

(defn- forward [gateway {:keys [request-method path-info query-string]} opts]
  (try
    (let [response (http/request
                    (merge {:method             request-method
                            :url                (str gateway path-info (when (seq query-string) (str "?" query-string)))
                            :as                 :stream
                            :redirect-strategy  :none
                            :throw-exceptions   false
                            :retry-handler      (constantly false)
                            :connection-timeout 3000
                            :socket-timeout     60000}
                           opts))
          {:keys [status headers body]} response]
      (if (or (<= 300 status 399) (>= status 500))
        (do
          (when body (.close ^InputStream body))
          (gateway-failure 502 (str "upstream-http-" status)))
        {:status  status
         :headers (into {"Cache-Control" "no-store"}
                        (for [k ["Content-Type" "Content-Disposition" "ETag"]
                              :let [v (get headers k)]
                              :when v]
                          [k v]))
         :body    body}))
    (catch SocketTimeoutException _
      (gateway-failure 504 "timeout"))
    (catch UnknownHostException _
      (gateway-failure 502 "dns"))
    (catch SSLException _
      (gateway-failure 502 "tls"))
    (catch SocketException _
      (gateway-failure 502 "connection"))
    (catch Exception _
      (gateway-failure 502 "transport"))))

(defn- relay [request opts]
  (if-let [gateway (gateway-origin)]
    (forward gateway request opts)
    (gateway-failure 503 "gateway-configuration")))

(defn handle
  "Handle a request after the /api/portfolio prefix and Metabase authentication."
  [enabled? {:keys [request-method path-info headers body] :as request}]
  (cond
    (not enabled?)
    (failure 404 "Portfolio proxy disabled")

    (and (settings/portfolio-proxy-restricted) (not (and api/*is-superuser?* (= :get request-method))))
    (failure 403 "Only administrators can read portfolio data")

    (and (= :get request-method) (read-path? path-info))
    (relay request {})

    (not (and (= :post request-method)
              (#{"/dashboard/generate" "/api/v1/calculations/import-csv"} path-info)))
    (failure 404 "Unknown portfolio operation")

    (not= origin (get headers "origin"))
    (failure 403 "Invalid origin")

    (= path-info "/dashboard/generate")
    ;; Ring has already decoded application/json into a map.
    (if (map? body)
      (relay request {:headers {"Origin" origin} :content-type :json :form-params body})
      (failure 400 "Expected a JSON object"))

    :else
    (let [mime (get headers "content-type" "")
          size (some-> (get headers "content-length") parse-long)]
      (cond
        (not (and (instance? InputStream body) (str/starts-with? mime "multipart/form-data;")))
        (failure 415 "Expected multipart form data")

        (not (and size (<= 1 size (+ (* 25 1024 1024) 65536))))
        (failure 413 "Missing or invalid upload size")

        :else
        (relay request {:headers {"Origin" origin "Content-Type" mime} :length size :body body})))))
