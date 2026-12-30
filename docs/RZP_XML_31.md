# RŽP implementation notes

- Public XML service version 3.1: `https://rzp.gov.cz/rzp/api3-c/srv/vw/v31/vwinterface/xml?lang=cs`
- Method: HTTP POST, `Content-Type: text/xml`.
- XML namespace: `urn:cz:isvs:rzp:schemas:VerejnaCast:v1`.
- Trade search requires `KriteriaZivnost/ZivnostKod` and `KriteriaZivnost/Adresa/Obec`.
- The published XSD defines repeated `PodnikatelSeznam` response elements. No paging or maximum-result parameter is defined in the request schema; therefore a municipality result that appears to hit a service-side cap must be flagged incomplete, not treated as exhaustive.
- A subject detail response distinguishes a natural person by `PodnikatelDetail/PodnikatelOsoba` and includes `SeznamZivnosti`; confirm the requested activity and its current authorization validity in the detail before storing a record as verified.
- Activity catalogue: `https://rzp.gov.cz/rzp/api-ext/srv/ciselniky/v1/publikace/std/ziv.xml`. Confirm the exact code from the downloaded XML; do not infer it from the activity label.
- Source: `https://rzp.gov.cz/docs/RZP02_XML_31.pdf`.

The application currently implements one municipality query and safe list parsing. A full nationwide process must use an authoritative municipality list (RÚIAN), perform detail lookups and confirm each natural-person authorization, then test result completeness in high-density municipalities. A municipality-by-municipality scan by itself is not a completeness guarantee.
