# 预置 ~/.m2 的温启动镜像：把 Maven 常用生命周期插件、JUnit4/JUnit5 与 surefire provider
# 提前下载进镜像，显著缩短 Java 任务首次构建时间。
#
# 构建：
#   docker build -f docker/maven-warm/Dockerfile -t coding-assistant-maven:3.9-jdk17-warm docker/maven-warm
# 使用（backend/.env）：
#   IMAGE_JAVA_MAVEN=coding-assistant-maven:3.9-jdk17-warm
#
# 说明：温启动只缓存“与具体项目无关”的插件与测试框架；项目自身依赖仍会在任务镜像构建时下载。
FROM maven:3.9-eclipse-temurin-17

WORKDIR /warm
RUN mkdir -p src/main/java/demo src/test/java/demo \
 && printf '%s' '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>warm</groupId><artifactId>warm</artifactId><version>1.0</version><properties><maven.compiler.release>17</maven.compiler.release></properties><dependencies><dependency><groupId>junit</groupId><artifactId>junit</artifactId><version>4.13.2</version><scope>test</scope></dependency><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId><version>5.11.3</version><scope>test</scope></dependency></dependencies></project>' > pom.xml \
 && printf '%s' 'package demo; public class Warm { public static int add(int a, int b) { return a + b; } }' > src/main/java/demo/Warm.java \
 && printf '%s' 'package demo; import org.junit.jupiter.api.Test; import static org.junit.jupiter.api.Assertions.assertEquals; class WarmTest { @Test void add() { assertEquals(3, Warm.add(1, 2)); } }' > src/test/java/demo/WarmTest.java \
 && mvn -B -q package \
 && mvn -B -q org.apache.maven.plugins:maven-clean-plugin:clean org.apache.maven.plugins:maven-install-plugin:install || true
RUN rm -rf /warm

WORKDIR /workspace
