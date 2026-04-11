FROM debezium/connect:2.7.3.Final

# The DB2 connector plugin is included in the Debezium Connect image,
# but the DB2 JDBC driver (db2jcc4.jar) is not bundled due to IBM licensing.
# Download it from IBM's Maven repository.
USER root
RUN mkdir -p /kafka/connect/debezium-connector-db2 && \
    curl -fsSL -o /kafka/connect/debezium-connector-db2/jcc.jar \
      "https://repo1.maven.org/maven2/com/ibm/db2/jcc/11.5.9.0/jcc-11.5.9.0.jar"
USER kafka
