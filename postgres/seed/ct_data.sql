--
-- PostgreSQL database dump
--

\restrict wUEbo4QfPAknyibIqfzbdwDGwDNb88olJOo1HahIQAYdgQfPW0dcgxHNq25myEv

-- Dumped from database version 18.1
-- Dumped by pg_dump version 18.6

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: accumulator_values; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.accumulator_values (
    id integer NOT NULL,
    accumulator_id text NOT NULL,
    group_key jsonb DEFAULT '{}'::jsonb NOT NULL,
    value double precision DEFAULT 0 NOT NULL,
    count bigint DEFAULT 0 NOT NULL,
    distinct_values jsonb DEFAULT '[]'::jsonb,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: accumulator_values_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.accumulator_values_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: accumulator_values_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.accumulator_values_id_seq OWNED BY public.accumulator_values.id;


--
-- Name: entities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.entities (
    tracker_id character varying(50) NOT NULL,
    entity_key character varying(200) NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: accumulator_values id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accumulator_values ALTER COLUMN id SET DEFAULT nextval('public.accumulator_values_id_seq'::regclass);


--
-- Data for Name: accumulator_values; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.accumulator_values (id, accumulator_id, group_key, value, count, distinct_values, updated_at) FROM stdin;
19	pick_qty	{"Company": "MRPCO", "Section": "01", "Pick Date": "2026-04-22", "Warehouse": "110", "Assignment": 226929}	2	2	[]	2026-04-22 20:00:37.716918+00
20	pick_qty_section	{"Company": "MRPCO", "Section": "01", "Pick Date": "2026-04-22", "Warehouse": "110"}	2	2	[]	2026-04-22 20:00:37.862071+00
23	pick_qty	{"Company": "MRPCO", "Section": "01", "Pick Date": "2026-04-24", "Warehouse": "110", "Assignment": 226930}	2	2	[]	2026-04-24 03:05:22.622696+00
27	pick_qty	{"Company": "MRPCO", "Section": "01", "Pick Date": "2026-04-24", "Warehouse": "110", "Assignment": 226931}	2	2	[]	2026-04-24 13:34:30.409548+00
24	pick_qty_section	{"Company": "MRPCO", "Section": "01", "Pick Date": "2026-04-24", "Warehouse": "110"}	4	4	[]	2026-04-24 13:34:30.546301+00
31	pick_qty	{"Company": "C1", "Section": null, "Pick Date": "2026-06-27 12:00:00", "Warehouse": null, "Assignment": null}	5	1	[]	2026-06-27 15:33:44.775578+00
32	pick_qty_section	{"Company": "C1", "Section": null, "Pick Date": "2026-06-27 12:00:00", "Warehouse": null}	5	1	[]	2026-06-27 15:33:44.989944+00
33	pick_qty	{"Company": "C2", "Section": null, "Pick Date": null, "Warehouse": null, "Assignment": null}	9	1	[]	2026-06-27 15:40:31.806082+00
34	pick_qty_section	{"Company": "C2", "Section": null, "Pick Date": null, "Warehouse": null}	9	1	[]	2026-06-27 15:40:31.941286+00
35	pick_qty	{"Company": null, "Section": null, "Pick Date": null, "Warehouse": null, "Assignment": "A1"}	8	2	[]	2026-06-27 18:43:31.103484+00
36	pick_qty_section	{"Company": null, "Section": null, "Pick Date": null, "Warehouse": null}	8	2	[]	2026-06-27 18:43:31.258582+00
\.


--
-- Data for Name: entities; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.entities (tracker_id, entity_key, data, created_at, updated_at) FROM stdin;
5b6b1cd3-b4c4-4ebc-a457-0c2f5d25dd24	WH1|ORD-1	{"created_at": "2026-04-11T13:24:55+00:00", "pick_count": 2, "last_status": "PICKED"}	2026-05-05 03:01:02.960943+00	2026-05-05 03:01:05.49947+00
\.


--
-- Name: accumulator_values_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.accumulator_values_id_seq', 38, true);


--
-- Name: accumulator_values accumulator_values_accumulator_id_group_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accumulator_values
    ADD CONSTRAINT accumulator_values_accumulator_id_group_key_key UNIQUE (accumulator_id, group_key);


--
-- Name: accumulator_values accumulator_values_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accumulator_values
    ADD CONSTRAINT accumulator_values_pkey PRIMARY KEY (id);


--
-- Name: entities entities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.entities
    ADD CONSTRAINT entities_pkey PRIMARY KEY (tracker_id, entity_key);


--
-- Name: entities_updated_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX entities_updated_at_idx ON public.entities USING btree (updated_at);


--
-- Name: idx_accval_accumulator_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_accval_accumulator_id ON public.accumulator_values USING btree (accumulator_id);


--
-- PostgreSQL database dump complete
--

\unrestrict wUEbo4QfPAknyibIqfzbdwDGwDNb88olJOo1HahIQAYdgQfPW0dcgxHNq25myEv

