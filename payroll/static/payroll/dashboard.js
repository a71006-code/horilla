(function () {
  "use strict";

  $(document).ready(function () {
    const staticUrl = $("#statiUrl").attr("data-url") || "";
    const myDate = new Date();
    let initYear = myDate.getFullYear();
    let initMonth = ("0" + myDate.getMonth()).slice(-2);
    if (initMonth === "00") {
      initMonth = "12";
      initYear = initYear - 1;
    }

    const perPage = 10;
    let startIndex = 0;
    let initialLoad = true;
    let cachedDataset = [];
    let cachedLabels = [];
    let axisLabelsCache = null;
    let employeeChartInstance = null;
    let departmentChartInstance = null;
    let activeEmployeeReq = null;
    let activeDeptReq = null;

    $("#monthYearField").val(initYear + "-" + initMonth);

    function escapeHtml(value) {
      return $("<div>").text(value == null ? "" : String(value)).html();
    }

    function isChartEmpty(chartData) {
      if (!chartData || !chartData.length) {
        return true;
      }
      return !chartData.some(
        (series) => Array.isArray(series.data) && series.data.some((v) => v !== 0)
      );
    }

    function destroyChart(instance, canvasId) {
      if (instance && typeof instance.destroy === "function") {
        instance.destroy();
      }
      const existing = typeof Chart !== "undefined" && Chart.getChart
        ? Chart.getChart(canvasId)
        : null;
      if (existing) {
        existing.destroy();
      }
    }

    function renderEmptyBox(containerSelector, imgName, message) {
      $(containerSelector).html(
        `<div class="pr-empty-compact">
          <img class="pr-empty-compact__img" src="${escapeHtml(staticUrl + "images/ui/" + imgName)}" alt="" />
          <h3 class="oh-404__subtitle pr-empty-compact__text">${escapeHtml(message)}</h3>
        </div>`
      );
    }

    function getAxisLabels(callback) {
      if (axisLabelsCache) {
        callback(axisLabelsCache);
        return;
      }
      $.ajax({
        url: "/payroll/get-language-code",
        type: "GET",
        success: (response) => {
          axisLabelsCache = {
            x: response.scale_x_text || "",
            y: response.scale_y_text || "",
          };
          callback(axisLabelsCache);
        },
        error: () => {
          callback({ x: "", y: "" });
        },
      });
    }

    function updateNavButtons() {
      const total = Object.values(cachedLabels || {}).length;
      $("#employee-previous").prop("disabled", startIndex <= 0);
      $("#payroll-employee-next").prop("disabled", startIndex + perPage >= total);
    }

    function renderEmployeeChartPage() {
      const labelValues = Object.values(cachedLabels || {});
      const slicedLabels = labelValues.slice(startIndex, startIndex + perPage);
      const slicedDataSet = (cachedDataset || []).map((item) => ({
        ...item,
        borderRadius: 4,
        data: Array.isArray(item.data)
          ? item.data.slice(startIndex, startIndex + perPage)
          : [],
      }));

      updateNavButtons();

      if (isChartEmpty(slicedDataSet)) {
        destroyChart(employeeChartInstance, "employeeChart");
        employeeChartInstance = null;
        return false;
      }

      getAxisLabels((axis) => {
        destroyChart(employeeChartInstance, "employeeChart");
        $("#employee_canvas_body").html('<canvas id="employeeChart"></canvas>');
        const canvas = document.getElementById("employeeChart");
        if (!canvas) {
          return;
        }
        const ctx = canvas.getContext("2d");
        const employeeChartData = {
          labels: slicedLabels,
          datasets: slicedDataSet,
        };

        employeeChartInstance = new Chart(ctx, {
          type: "bar",
          data: employeeChartData,
          options: {
            responsive: true,
            plugins: {
              legend: {
                position: "bottom",
                labels: { boxWidth: 12, usePointStyle: true },
              },
            },
            scales: {
              x: {
                stacked: true,
                grid: { display: false },
                title: {
                  display: Boolean(axis.x),
                  text: axis.x,
                  font: { weight: "600", size: 13 },
                },
              },
              y: {
                stacked: true,
                grid: { color: "rgba(148, 163, 184, 0.2)" },
                title: {
                  display: Boolean(axis.y),
                  text: axis.y,
                  font: { weight: "600", size: 13 },
                },
              },
            },
          },
        });

        $("#employeeChart").off("click.prChart").on("click.prChart", function (event) {
          const activeBars = employeeChartInstance.getElementsAtEventForMode(
            event,
            "index",
            { intersect: true },
            true
          );

          if (activeBars.length > 0) {
            const clickedBarIndex = activeBars[0].index;
            const clickedLabel = employeeChartData.labels[clickedBarIndex];
            localStorage.removeItem("savedFilters");
            const selectedDate = $("#monthYearField").val() || "";
            const [year, month] = selectedDate.split("-");
            window.location.href =
              "/payroll/view-payslip?month=" +
              encodeURIComponent(month || "") +
              "&year=" +
              encodeURIComponent(year || "") +
              "&search=" +
              encodeURIComponent(clickedLabel || "");
          }
        });
      });

      return true;
    }

    function employeeChartView() {
      const period = $("#monthYearField").val();
      if (activeEmployeeReq && activeEmployeeReq.readyState !== 4) {
        activeEmployeeReq.abort();
      }

      activeEmployeeReq = $.ajax({
        url: "/payroll/dashboard-employee-chart",
        type: "GET",
        dataType: "json",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        data: { period: period },
        success: (response) => {
          cachedDataset = response.dataset || [];
          cachedLabels = response.labels || [];
          const employees = response.employees || [];

          $("#select_employee").empty().append("<option></option>");
          $.each(employees, function (_key, item) {
            $("#select_employee").append(
              $("<option>", {
                value: item[0],
                text: item[1] + " " + item[2],
              })
            );
          });

          if (!renderEmployeeChartPage()) {
            renderEmptyBox("#employee_canvas_body", "no-money.png", response.message);
          }
        },
        error: (_xhr, status) => {
          if (status !== "abort") {
            renderEmptyBox("#employee_canvas_body", "no-money.png", "");
          }
        },
      });
    }

    function payslipDetails() {
      const period = $("#monthYearField").val();
      $.ajax({
        url: "/payroll/dashboard-payslip-details",
        type: "GET",
        dataType: "json",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        data: { period: period },
        success: (response) => {
          $(".payslip-number").text(response.no_of_emp);
          $(".payslip-amount").text(response.total_amount);
        },
      });
    }

    function renderDepartmentChart(dataSet, labels) {
      destroyChart(departmentChartInstance, "departmentChart");
      $("#department_canvas_body").html('<canvas id="departmentChart"></canvas>');
      const canvas = document.getElementById("departmentChart");
      if (!canvas) {
        return;
      }

      const departmentChartData = {
        labels: labels,
        datasets: dataSet,
      };

      departmentChartInstance = new Chart(canvas, {
        type: "pie",
        data: departmentChartData,
        options: {
          responsive: true,
          plugins: {
            legend: {
              position: "bottom",
              labels: { boxWidth: 12, usePointStyle: true },
            },
          },
        },
      });

      $("#departmentChart").off("click.prChart").on("click.prChart", function (event) {
        const activeBars = departmentChartInstance.getElementsAtEventForMode(
          event,
          "index",
          { intersect: true },
          true
        );

        if (activeBars.length > 0) {
          const clickedBarIndex = activeBars[0].index;
          const clickedLabel = departmentChartData.labels[clickedBarIndex];
          const period = $("#monthYearField").val() || "";
          window.location.href =
            `/payroll/view-payslip?start_date=${encodeURIComponent(period + "-01")}&department=${encodeURIComponent(clickedLabel || "")}`;
        }
      });
    }

    function departmentChartView() {
      const period = $("#monthYearField").val();
      if (activeDeptReq && activeDeptReq.readyState !== 4) {
        activeDeptReq.abort();
      }

      activeDeptReq = $.ajax({
        url: "/payroll/dashboard-department-chart",
        type: "GET",
        dataType: "json",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        data: { period: period },
        success: (response) => {
          const dataSet = response.dataset || [];
          const labels = response.labels || [];
          const departmentTotal = response.department_total || [];

          if (departmentTotal.length !== 0) {
            $("#department_total").empty().show();
            $("#department_total_empty").hide();
            $.each(departmentTotal, function (_key, value) {
              const li = $('<li class="pr-dashboard-list__item department"></li>');
              li.append($('<span class="department_item"></span>').text(value.department));
              li.append($('<span class="pr-num fw-semibold"></span>').text(Number(value.amount).toFixed(2)));
              $("#department_total").append(li);
            });
          } else {
            $("#department_total").hide();
            $("#department_total_empty").show();
            renderEmptyBox("#department_total_empty", "money.png", response.message);
          }

          if (isChartEmpty(dataSet)) {
            destroyChart(departmentChartInstance, "departmentChart");
            departmentChartInstance = null;
            renderEmptyBox("#department_canvas_body", "no-money.png", response.message);
          } else {
            renderDepartmentChart(dataSet, labels);
          }
        },
      });
    }

    function contractEnding(isInitial) {
      const period = $("#monthYearField").val() || "";
      const dateParts = period.split("-");
      const year = dateParts[0];
      const month = parseInt(dateParts[1], 10);

      let targetDate;
      if (isInitial) {
        targetDate = new Date();
      } else {
        targetDate = new Date(Number(year), (month || 1) - 1, 1);
      }
      const lang = $("#main-section-data").attr("data-lang") || undefined;
      const formattedDate = targetDate.toLocaleDateString(lang, {
        month: "long",
        year: "numeric",
      });

      $.ajax({
        url: "/payroll/dashboard-contract-ending",
        type: "GET",
        dataType: "json",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        data: {
          period: period,
          initialLoad: isInitial,
        },
        success: (response) => {
          const contractEnd = response.contract_end || [];
          $(".contract-number").text(`${formattedDate} : ${contractEnd.length}`);

          if (contractEnd.length !== 0) {
            $("#contract_ending").empty();
            $.each(contractEnd, function (_key, value) {
              const li = $('<li class="pr-dashboard-list__item contract_id"></li>').attr(
                "data-id",
                value.contract_id
              );
              li.text(value.contract_name);
              $("#contract_ending").append(li);
            });
          } else {
            renderEmptyBox("#contract_ending", "contract.png", response.message);
          }
        },
      });
    }

    employeeChartView();
    payslipDetails();
    departmentChartView();
    contractEnding(initialLoad);

    $("#monthYearField").on("change", function () {
      initialLoad = false;
      startIndex = 0;
      employeeChartView();
      payslipDetails();
      departmentChartView();
      contractEnding(initialLoad);
    });

    $("#payroll-employee-next").on("click", function () {
      const total = Object.values(cachedLabels || {}).length;
      if (startIndex + perPage < total) {
        startIndex += perPage;
        renderEmployeeChartPage();
      }
    });

    $("#employee-previous").on("click", function () {
      if (startIndex > 0) {
        startIndex = Math.max(0, startIndex - perPage);
        renderEmployeeChartPage();
      }
    });

    $(".filter").on("click", function () {
      $("#back_button").removeClass("d-none");
    });

    $("#contract_ending").on("click", ".contract_id", function () {
      const contractId = $(this).data("id");
      $.ajax({
        url: "/payroll/single-contract-view/" + contractId,
        type: "GET",
        dataType: "html",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        data: { dashboard: "dashboard" },
        success: (response) => {
          $("#ContractModal").toggleClass("oh-modal--show");
          $("#contract_target").html(response);
        },
      });
    });

    $("#ContractModal").on("click", ".oh-modal__close", function () {
      $("#ContractModal").removeClass("oh-modal--show");
    });

    $("#department_total").on("click", ".department", function () {
      const department = $(this).children(".department_item").text();
      const period = $("#monthYearField").val() || "";
      window.location.href = `/payroll/view-payslip?start_date=${encodeURIComponent(
        period + "-01"
      )}&department=${encodeURIComponent(department)}`;
    });
  });
})();
