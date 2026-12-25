(ns metabase.curves.rest.factor-analysis
  "Authenticated IRRBB bridge to the loopback portfolio calculator."
  (:require
   [metabase.api.common :as api]
   [metabase.api.macros :as api.macros]
   [metabase.util.json :as json]
   [metabase.util.malli.registry :as mr])
  (:import
   (java.io IOException)
   (java.net URI)
   (java.net.http HttpClient HttpRequest HttpRequest$BodyPublishers HttpResponse HttpResponse$BodyHandlers)
   (java.nio.charset StandardCharsets)
   (java.time Duration)))

(set! *warn-on-reflection* true)

(def ^:private ^HttpClient client
  (-> (HttpClient/newBuilder) (.connectTimeout (Duration/ofSeconds 3)) .build))

(def ^:private unavailable
  {:status 503 :headers {"Cache-Control" "no-store"}
   :body {:message "Сервис факторного анализа временно недоступен."}})

(mr/def ::report-request
  [:map {:closed true}
   [:mode [:enum "demo" "alternative" "calendar" "postgres" "team-runs" "metric-demo" "metric-csv"]]
   [:market_bps {:optional true} [:and number? [:>= 0] [:<= 10000]]]
   ;; The Python calculator owns validation of the uploaded portfolio and CSV contracts.
   [:dataset {:optional true} [:map {:closed false}]]])

(defn- request-calculator [path body limit timeout]
  (let [payload (.getBytes ^String (json/encode body) StandardCharsets/UTF_8)]
    (if (> (alength payload) limit)
      {:status 413 :headers {"Cache-Control" "no-store"}
       :body {:message "Данные запроса слишком большие."}}
      (try
        (let [request (-> (HttpRequest/newBuilder (URI/create (str "http://127.0.0.1:8767" path)))
                          (.timeout (Duration/ofSeconds timeout))
                          (.header "Content-Type" "application/json")
                          (.POST (HttpRequest$BodyPublishers/ofByteArray payload))
                          .build)
              ^HttpResponse upstream (.send client request (HttpResponse$BodyHandlers/ofString))]
          {:status (.statusCode upstream)
           :headers {"Cache-Control" "no-store"}
           :body (json/decode (.body upstream))})
        (catch IOException _ unavailable)
        (catch InterruptedException _
          (.interrupt (Thread/currentThread))
          unavailable)))))

(api.macros/defendpoint :post "/report"
  "Run PV attribution on demo, uploaded or published portfolio snapshots. Restricted to administrators pending a dedicated IRRBB role."
  [_route-params _query-params body :- ::report-request]
  (api/check-superuser)
  (request-calculator "/report" body (* 4 1024 1024) 55))

(api.macros/defendpoint :post "/ask"
  "Explain the selected dashboard facts using the configured portfolio assistant."
  [_route-params _query-params body :- [:map {:closed true}
                                        [:question :string]
                                        [:facts [:vector [:map {:closed false}]]]
                                        [:history {:optional true} [:vector :string]]]]
  (api/check-superuser)
  (request-calculator "/ask" body 64000 90))
