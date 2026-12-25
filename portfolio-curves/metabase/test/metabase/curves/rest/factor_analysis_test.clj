(ns metabase.curves.rest.factor-analysis-test
  (:require
   [clojure.test :refer [deftest is use-fixtures]]
   [metabase.api.macros :as api.macros]
   [metabase.curves.rest.factor-analysis :as factor-analysis]
   [metabase.test :as mt]
   [metabase.test.fixtures :as fixtures]))

(use-fixtures :once (fixtures/initialize :db :web-server))

(deftest report-input-validation-test
  (mt/user-http-request :rasta :post 403 "factor-analysis/report" {:mode "alternative" :market_bps 37.5})
  (mt/user-http-request :crowberto :post 400 "factor-analysis/report" {:mode "alternative" :market_bps -1})
  (mt/user-http-request :crowberto :post 400 "factor-analysis/report" {:mode "alternative" :market_bps 10001}))


(deftest dataset-passes-through-request-decoder-test
  (let [request {:mode "team-runs"
                 :market_bps 37.5
                 :dataset {:runs [{:as_of "2026-01-02"
                                   :cards {(keyword "101") {:currency_id 643}}
                                   :payments [{:event "principal" :amount "100"}]}]}}]
    (is (= request (api.macros/decode-and-validate-params :body ::factor-analysis/report-request request)))))


(deftest assistant-requires-admin-test
  (let [request {:question "Почему изменился PV?"
                 :facts [{:id "comparison" :text "PV снизилась" :source "comparison"}]
                 :history []}]
    (mt/user-http-request :rasta :post 403 "factor-analysis/ask" request)))
